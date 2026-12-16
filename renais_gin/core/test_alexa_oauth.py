import base64
import hashlib
from urllib.parse import parse_qs, urlencode, urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from .alexa_oauth import get_user_for_alexa_access_token
from .models import AlexaAuthorizationCode, AlexaToken

User = get_user_model()
REDIRECT_URI = "https://pitangui.amazon.com/api/skill/link/test-skill"
VERIFIER = "a" * 43


def challenge(verifier=VERIFIER):
    return base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("ascii")).digest()
    ).rstrip(b"=").decode("ascii")


@override_settings(
    ALEXA_OAUTH_CLIENT_ID="renais-skill-client",
    ALEXA_OAUTH_CLIENT_SECRET="test-only-secret",
    ALEXA_OAUTH_REDIRECT_URIS=(REDIRECT_URI,),
    ALEXA_OAUTH_REQUIRE_PKCE=True,
    ALEXA_OAUTH_ALLOWED_SCOPES=frozenset({"profile"}),
    ALEXA_OAUTH_ACCESS_TOKEN_LIFETIME_SECONDS=3600,
    ALEXA_OAUTH_REFRESH_TOKEN_LIFETIME_DAYS=365,
)
class AlexaOAuthTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="alexa-user", password="test-only-password"
        )
        self.client.force_login(self.user)
        self.authorize_url = reverse("core:alexa_oauth_authorize")
        self.token_url = reverse("core:alexa_oauth_token")
        self.query = {
            "client_id": "renais-skill-client",
            "redirect_uri": REDIRECT_URI,
            "response_type": "code",
            "state": "alexa-state-123",
            "scope": "profile",
            "code_challenge": challenge(),
            "code_challenge_method": "S256",
        }

    def authorize_code(self):
        response = self.client.get(self.authorize_url, self.query)
        self.assertEqual(response.status_code, 200)
        response = self.client.post(
            self.authorize_url + "?" + urlencode(self.query),
            {"decision": "approve"},
        )
        self.assertEqual(response.status_code, 302)
        query = parse_qs(urlsplit(response.url).query)
        self.assertEqual(query["state"], ["alexa-state-123"])
        return query["code"][0]

    def token_request(self, values):
        return self.client.post(self.token_url, {
            "client_id": "renais-skill-client",
            "client_secret": "test-only-secret",
            **values,
        })

    def test_login_is_required_for_authorization(self):
        self.client.logout()
        response = self.client.get(self.authorize_url, self.query)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)
        self.assertIn("next=", response.url)

    def test_redirect_uri_must_be_exactly_allowlisted(self):
        query = {**self.query, "redirect_uri": "https://attacker.example/steal"}
        response = self.client.get(self.authorize_url, query)
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("attacker.example", response.url)

    def test_pkce_is_required(self):
        query = {
            key: value for key, value in self.query.items()
            if key not in {"code_challenge", "code_challenge_method"}
        }
        response = self.client.get(self.authorize_url, query)
        self.assertEqual(response.status_code, 400)

    def test_explicit_consent_is_required(self):
        self.client.get(self.authorize_url, self.query)
        response = self.client.post(
            self.authorize_url + "?" + urlencode(self.query),
            {"decision": "deny"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(AlexaAuthorizationCode.objects.count(), 0)
        query = parse_qs(urlsplit(response.url).query)
        self.assertEqual(query["error"], ["access_denied"])
        self.assertEqual(query["state"], ["alexa-state-123"])

    def test_code_exchange_returns_hashed_user_tokens_and_prevents_replay(self):
        code = self.authorize_code()
        response = self.token_request({
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "code_verifier": VERIFIER,
        })
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["token_type"], "bearer")
        grant = AlexaToken.objects.get(user=self.user)
        self.assertNotEqual(grant.access_token_hash, payload["access_token"])
        self.assertNotEqual(grant.refresh_token_hash, payload["refresh_token"])
        self.assertEqual(get_user_for_alexa_access_token(payload["access_token"]), self.user)

        replay = self.token_request({
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "code_verifier": VERIFIER,
        })
        self.assertEqual(replay.status_code, 400)
        self.assertEqual(replay.json()["error"], "invalid_grant")

    def test_wrong_verifier_is_rejected(self):
        code = self.authorize_code()
        response = self.token_request({
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "code_verifier": "b" * 43,
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "invalid_grant")
        self.assertFalse(AlexaToken.objects.filter(user=self.user).exists())

    def test_refresh_token_rotates_and_invalidates_previous_access_token(self):
        code = self.authorize_code()
        first = self.token_request({
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "code_verifier": VERIFIER,
        }).json()
        response = self.token_request({
            "grant_type": "refresh_token",
            "refresh_token": first["refresh_token"],
        })
        self.assertEqual(response.status_code, 200)
        second = response.json()
        self.assertNotEqual(first["access_token"], second["access_token"])
        self.assertNotEqual(first["refresh_token"], second["refresh_token"])
        self.assertIsNone(get_user_for_alexa_access_token(first["access_token"]))
        self.assertEqual(get_user_for_alexa_access_token(second["access_token"]), self.user)
        replay = self.token_request({
            "grant_type": "refresh_token",
            "refresh_token": first["refresh_token"],
        })
        self.assertEqual(replay.status_code, 400)

    def test_invalid_client_is_rejected_without_cacheable_response(self):
        response = self.client.post(self.token_url, {
            "grant_type": "refresh_token",
            "refresh_token": "anything",
            "client_id": "renais-skill-client",
            "client_secret": "wrong-secret",
        })
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"], "invalid_client")
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_user_can_disconnect_alexa_and_revoke_tokens(self):
        code = self.authorize_code()
        token = self.token_request({
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "code_verifier": VERIFIER,
        }).json()["access_token"]
        response = self.client.post(
            reverse("core:alexa_account"), {"action": "disconnect"}
        )
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(get_user_for_alexa_access_token(token))
        self.assertIsNotNone(AlexaToken.objects.get(user=self.user).revoked_at)

    @override_settings(
        ALEXA_OAUTH_CLIENT_ID="",
        ALEXA_OAUTH_CLIENT_SECRET="",
        ALEXA_OAUTH_REDIRECT_URIS=(),
    )
    def test_integration_stays_disabled_without_operator_credentials(self):
        response = self.client.get(self.authorize_url, self.query)
        self.assertEqual(response.status_code, 503)
        self.assertContains(response, "not configured", status_code=503)
