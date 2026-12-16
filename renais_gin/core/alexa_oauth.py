"""OAuth 2.0 authorization-code endpoints for Alexa skill account linking."""

import base64
import hashlib
import hmac
import re
import secrets
from datetime import timedelta
from urllib.parse import urlencode, urlsplit, urlunsplit

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST

from .models import AlexaAuthorizationCode, AlexaToken

_VERIFIER = re.compile(r"^[A-Za-z0-9._~-]{43,128}$")
_CHALLENGE = re.compile(r"^[A-Za-z0-9_-]{43,128}$")


def _configured():
    return bool(
        settings.ALEXA_OAUTH_CLIENT_ID
        and settings.ALEXA_OAUTH_CLIENT_SECRET
        and settings.ALEXA_OAUTH_REDIRECT_URIS
    )


def _error(code, status=400):
    response = JsonResponse({"error": code}, status=status)
    response["Cache-Control"] = "no-store"
    response["Pragma"] = "no-cache"
    return response


def _digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _no_store(response):
    response["Cache-Control"] = "no-store"
    response["Pragma"] = "no-cache"
    return response


def _with_query(url, values):
    parts = urlsplit(url)
    added = urlencode(values)
    query = f"{parts.query}&{added}" if parts.query else added
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment))


def _validate_authorize_query(request):
    if not _configured():
        return None, "Alexa account linking is not configured on this site."
    query = request.GET
    client_id = query.get("client_id", "")
    redirect_uri = query.get("redirect_uri", "")
    state = query.get("state", "")
    scope = query.get("scope", "").strip()
    if not hmac.compare_digest(client_id, settings.ALEXA_OAUTH_CLIENT_ID):
        return None, "The Alexa client is not recognized."
    if not redirect_uri or redirect_uri not in settings.ALEXA_OAUTH_REDIRECT_URIS:
        return None, "The Alexa redirect URL is not registered."
    if query.get("response_type") != "code":
        return None, "Only the authorization-code flow is supported."
    if not state or len(state) > 512:
        return None, "The Alexa request is missing a valid state value."
    if len(scope) > 255:
        return None, "The requested scope is too long."
    scopes = set(scope.split())
    if scopes and not scopes.issubset(settings.ALEXA_OAUTH_ALLOWED_SCOPES):
        return None, "The Alexa skill requested a scope that is not enabled."

    challenge = query.get("code_challenge", "")
    method = query.get("code_challenge_method", "")
    if settings.ALEXA_OAUTH_REQUIRE_PKCE and not challenge:
        return None, "PKCE is required for Alexa account linking."
    if challenge and (not _CHALLENGE.fullmatch(challenge) or method != "S256"):
        return None, "Only valid S256 PKCE challenges are supported."
    if not challenge and method:
        return None, "A PKCE method was supplied without a challenge."
    return {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "state": state,
        "scope": scope,
        "challenge": challenge,
    }, None


@login_required
@require_http_methods(["GET", "POST"])
def alexa_authorize(request):
    data, error = _validate_authorize_query(request)
    if error:
        return render(
            request,
            "core/alexa_error.html",
            {"error_message": error},
            status=503 if not _configured() else 400,
        )
    if request.method == "GET":
        return render(
            request,
            "core/alexa_authorize.html",
            {"requested_scope": data["scope"]},
        )
    if request.POST.get("decision") != "approve":
        return redirect(_with_query(
            data["redirect_uri"],
            {"error": "access_denied", "state": data["state"]},
        ))

    code = secrets.token_urlsafe(48)
    AlexaAuthorizationCode.objects.create(
        code_hash=_digest(code),
        user=request.user,
        client_id=data["client_id"],
        redirect_uri=data["redirect_uri"],
        code_challenge=data["challenge"],
        code_challenge_method="S256",
        scope=data["scope"],
        expires_at=timezone.now() + timedelta(minutes=5),
    )
    return redirect(_with_query(
        data["redirect_uri"],
        {"code": code, "state": data["state"]},
    ))


def _client_credentials(request):
    header = request.headers.get("Authorization", "")
    if header.startswith("Basic "):
        try:
            raw = base64.b64decode(header[6:].strip(), validate=True).decode("utf-8")
            return raw.split(":", 1)
        except (ValueError, UnicodeDecodeError):
            return None, None
    return request.POST.get("client_id", ""), request.POST.get("client_secret", "")


def _valid_client(request):
    client_id, client_secret = _client_credentials(request)
    return bool(
        client_id
        and client_secret
        and hmac.compare_digest(client_id, settings.ALEXA_OAUTH_CLIENT_ID)
        and hmac.compare_digest(client_secret, settings.ALEXA_OAUTH_CLIENT_SECRET)
    )


def _token_response(access, refresh):
    return _no_store(JsonResponse({
        "access_token": access,
        "token_type": "bearer",
        "expires_in": settings.ALEXA_OAUTH_ACCESS_TOKEN_LIFETIME_SECONDS,
        "refresh_token": refresh,
    }))


def _new_tokens(user, client_id, scope):
    access = secrets.token_urlsafe(48)
    refresh = secrets.token_urlsafe(64)
    now = timezone.now()
    AlexaToken.objects.create(
        user=user,
        client_id=client_id,
        access_token_hash=_digest(access),
        refresh_token_hash=_digest(refresh),
        scope=scope,
        access_expires_at=now + timedelta(
            seconds=settings.ALEXA_OAUTH_ACCESS_TOKEN_LIFETIME_SECONDS
        ),
        refresh_expires_at=now + timedelta(
            days=settings.ALEXA_OAUTH_REFRESH_TOKEN_LIFETIME_DAYS
        ),
    )
    return access, refresh


@csrf_exempt
@require_POST
def alexa_token(request):
    """Exchange a code or refresh token for Alexa bearer credentials."""
    if not _configured():
        return _error("server_error", status=503)
    if not _valid_client(request):
        response = _error("invalid_client", status=401)
        response["WWW-Authenticate"] = 'Basic realm="Renais Gin Alexa OAuth"'
        return response

    grant_type = request.POST.get("grant_type", "")
    if grant_type == "authorization_code":
        code = request.POST.get("code", "")
        redirect_uri = request.POST.get("redirect_uri", "")
        verifier = request.POST.get("code_verifier", "")
        if not code or not redirect_uri:
            return _error("invalid_request")
        if settings.ALEXA_OAUTH_REQUIRE_PKCE and not _VERIFIER.fullmatch(verifier):
            return _error("invalid_grant")
        now = timezone.now()
        with transaction.atomic():
            authorization = (
                AlexaAuthorizationCode.objects.select_for_update()
                .filter(code_hash=_digest(code))
                .first()
            )
            if (
                authorization is None
                or authorization.used_at is not None
                or authorization.expires_at <= now
                or authorization.client_id != settings.ALEXA_OAUTH_CLIENT_ID
                or not hmac.compare_digest(authorization.redirect_uri, redirect_uri)
            ):
                return _error("invalid_grant")
            if authorization.code_challenge:
                if not _VERIFIER.fullmatch(verifier):
                    return _error("invalid_grant")
                challenge = base64.urlsafe_b64encode(
                    hashlib.sha256(verifier.encode("ascii")).digest()
                ).rstrip(b"=").decode("ascii")
                if not hmac.compare_digest(challenge, authorization.code_challenge):
                    return _error("invalid_grant")
            authorization.used_at = now
            authorization.save(update_fields=["used_at"])
            access, refresh = _new_tokens(
                authorization.user, authorization.client_id, authorization.scope
            )
        return _token_response(access, refresh)

    if grant_type == "refresh_token":
        refresh = request.POST.get("refresh_token", "")
        if not refresh:
            return _error("invalid_request")
        now = timezone.now()
        with transaction.atomic():
            grant = (
                AlexaToken.objects.select_for_update()
                .filter(refresh_token_hash=_digest(refresh))
                .first()
            )
            if (
                grant is None
                or grant.revoked_at is not None
                or grant.refresh_expires_at <= now
                or grant.client_id != settings.ALEXA_OAUTH_CLIENT_ID
                or not grant.user.is_active
            ):
                return _error("invalid_grant")
            access = secrets.token_urlsafe(48)
            new_refresh = secrets.token_urlsafe(64)
            grant.access_token_hash = _digest(access)
            grant.refresh_token_hash = _digest(new_refresh)
            grant.access_expires_at = now + timedelta(
                seconds=settings.ALEXA_OAUTH_ACCESS_TOKEN_LIFETIME_SECONDS
            )
            grant.refresh_expires_at = now + timedelta(
                days=settings.ALEXA_OAUTH_REFRESH_TOKEN_LIFETIME_DAYS
            )
            grant.save(update_fields=[
                "access_token_hash", "refresh_token_hash",
                "access_expires_at", "refresh_expires_at",
            ])
        return _token_response(access, new_refresh)

    return _error("unsupported_grant_type")


@login_required
@require_http_methods(["GET", "POST"])
def alexa_account(request):
    if request.method == "POST" and request.POST.get("action") == "disconnect":
        now = timezone.now()
        AlexaToken.objects.filter(
            user=request.user, revoked_at__isnull=True
        ).update(revoked_at=now)
        AlexaAuthorizationCode.objects.filter(
            user=request.user, used_at__isnull=True
        ).update(used_at=now)
        messages.success(request, "Alexa access has been disconnected from your Renais Gin account.")
        return redirect("core:alexa_account")

    active = AlexaToken.objects.filter(
        user=request.user,
        revoked_at__isnull=True,
        refresh_expires_at__gt=timezone.now(),
    ).exists()
    return render(request, "core/alexa_account.html", {
        "alexa_link_active": active,
        "alexa_link_configured": _configured(),
    })


def get_user_for_alexa_access_token(raw_access_token):
    """Resolve a non-expired, non-revoked Alexa bearer token to its Renais Gin user."""
    if not isinstance(raw_access_token, str) or not raw_access_token:
        return None
    grant = (
        AlexaToken.objects.select_related("user")
        .filter(
            access_token_hash=_digest(raw_access_token),
            revoked_at__isnull=True,
            access_expires_at__gt=timezone.now(),
            user__is_active=True,
        )
        .first()
    )
    return grant.user if grant else None
