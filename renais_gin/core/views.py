import hashlib
import json
import logging
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, RequestDataTooBig
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.db.models import Avg, Count, Exists, OuterRef, Q
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from .ai import (
    AIServiceError,
    assess_pledge_readiness,
    generate_pledge_coaching,
    translate_interface_strings,
)
from .forms import (
    BottleRegistrationForm,
    CommunityCircleForm,
    GinTastingLogForm,
    PDFUploadForm,
    PledgeCoachForm,
    PledgeSubmissionForm,
    SignupForm,
)
from .goodwill import get_goodwill_digest
from .gin_catalog import FLAVOR_LABELS, GIN_BY_SLUG, GIN_CATALOG, STYLE_FILTERS
from .holiday_images import (
    country_display_name,
    get_or_generate_holiday_image,
    holiday_art_direction,
    is_image_generation_available,
)
from .models import (
    AIUsageDailyQuota,
    AIUsageRecord,
    Bottle,
    CommunityCircle,
    GeneratedReport,
    GinShelfItem,
    GinTastingLog,
    HolidayImageCache,
    KarmaPledge,
    MovementMetrics,
    PledgeVote,
    UserPDFDocument,
    UserProfile,
)
from .locales import LANGUAGE_NAMES
from .services import (
    HolidayCalendarService,
    MovementMetricsService,
    PersonalizationService,
    PledgeClassificationService,
)

logger = logging.getLogger(__name__)


@require_http_methods(["POST"])
def api_translate_interface(request):
    """Translate public UI text in bounded batches; user-authored text is excluded client-side."""
    try:
        payload = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": "Invalid translation request."}, status=400)
    language = payload.get("language") if isinstance(payload, dict) else None
    strings = payload.get("strings") if isinstance(payload, dict) else None
    if not isinstance(language, str) or language not in LANGUAGE_NAMES or language == "en":
        return JsonResponse({"error": "Unsupported language."}, status=400)
    if (
        not isinstance(strings, list)
        or not strings
        or len(strings) > 250
        or any(
            not isinstance(item, str) or not item.strip() or len(item) > 2000
            for item in strings
        )
        or sum(map(len, strings)) > 20000
    ):
        return JsonResponse({"error": "Translation batch is too large or invalid."}, status=400)

    missing = []
    translations = {}
    for source in dict.fromkeys(strings):
        cache_key = "ui-translation:" + language + ":" + hashlib.sha256(
            source.encode("utf-8")
        ).hexdigest()
        cached = cache.get(cache_key)
        if isinstance(cached, str):
            translations[source] = cached
        else:
            missing.append(source)

    if missing:
        remote_addr = request.META.get("REMOTE_ADDR", "unknown")
        throttle_key = "ui-translation-rate:" + hashlib.sha256(
            remote_addr.encode("utf-8")
        ).hexdigest()
        hourly_key = throttle_key + ":hour"
        cache.add(hourly_key, 0, timeout=3600)
        try:
            request_count = cache.incr(throttle_key)
        except ValueError:
            cache.add(throttle_key, 1, timeout=60)
            request_count = 1
        try:
            hourly_count = cache.incr(hourly_key)
        except ValueError:
            cache.add(hourly_key, 1, timeout=3600)
            hourly_count = 1
        if request_count > 20 or hourly_count > 60:
            return JsonResponse(
                {"error": "Please wait before requesting more translations."},
                status=429,
            )
        try:
            translated = translate_interface_strings(missing, LANGUAGE_NAMES[language])
        except AIServiceError:
            logger.info("Interface translation unavailable for %s", language)
            return JsonResponse(
                {"error": "Translation is unavailable. Check the configured AI provider."},
                status=503,
            )
        for source, result in zip(missing, translated):
            cache_key = "ui-translation:" + language + ":" + hashlib.sha256(
                source.encode("utf-8")
            ).hexdigest()
            cache.set(cache_key, result, timeout=60 * 60 * 24 * 30)
            translations[source] = result
    return JsonResponse({"translations": translations})


def _escape_reportlab_text(value):
    """Treat user-controlled content as plain text in ReportLab Paragraphs."""
    return escape(str(value))


@login_required
def dashboard(request):
    """User dashboard view"""
    user_bottles = Bottle.objects.filter(registered_to=request.user).annotate(
        has_pledge=Exists(
            KarmaPledge.objects.filter(
                user=request.user,
                bottle_id=OuterRef("pk"),
            )
        )
    )
    user_pledges = (
        KarmaPledge.objects.filter(user=request.user)
        .annotate(
            community_support_count=Count(
                "votes",
                filter=Q(votes__stage="community", votes__approval=True),
            )
        )
        .select_related("bottle")
    )
    review_exists = PledgeVote.objects.filter(
        pledge_id=OuterRef("pk"),
        voter=request.user,
    )
    reviewable_pledges = (
        KarmaPledge.objects.filter(status__in=("pending", "needs_review"))
        .exclude(user=request.user)
        .annotate(has_reviewed=Exists(review_exists))
        .filter(has_reviewed=False)
        .annotate(
            community_support_count=Count(
                "votes",
                filter=Q(votes__stage="community", votes__approval=True),
            )
        )
        .select_related("user", "bottle")
        .order_by("timestamp", "pk")[:10]
    )
    supportable_pledges = (
        KarmaPledge.objects.filter(status="approved")
        .exclude(user=request.user)
        .annotate(has_reviewed=Exists(review_exists))
        .filter(has_reviewed=False)
        .annotate(
            community_support_count=Count(
                "votes",
                filter=Q(votes__stage="community", votes__approval=True),
            )
        )
        .select_related("user", "bottle")
        .order_by("-timestamp", "pk")[:10]
    )
    trusted_reviewable_pledges = KarmaPledge.objects.none()
    if request.user.has_perm("core.review_trusted_pledge"):
        trusted_reviewable_pledges = (
            KarmaPledge.objects.filter(status="needs_trusted_review")
            .exclude(user=request.user)
            .annotate(has_reviewed=Exists(review_exists))
            .filter(has_reviewed=False)
            .select_related("user", "bottle")
            .order_by("timestamp", "pk")[:10]
        )
    bottles_without_pledges = user_bottles.filter(has_pledge=False)

    # Get personalized recommendations
    recommendations = PersonalizationService.generate_recommendations(request.user)

    metrics = MovementMetricsService.get_current_metrics()
    try:
        profile = request.user.userprofile
    except UserProfile.DoesNotExist:
        profile = None
    holiday_region_codes = HolidayCalendarService.supported_regions()
    holiday_country = HolidayCalendarService.country_code_for(
        getattr(profile, "country", "")
    )
    if holiday_country == "UK" and "GB" in holiday_region_codes:
        holiday_country = "GB"
    holiday_regions = sorted(
        (
            (country_code, country_display_name(country_code))
            for country_code in holiday_region_codes
            if country_code != "UK" or "GB" not in holiday_region_codes
        ),
        key=lambda region: region[1].casefold(),
    )
    holiday_geolocation_country = (
        request.headers.get("CF-IPCountry", "").strip().upper()
    )
    if holiday_geolocation_country == "UK" and "GB" in holiday_region_codes:
        holiday_geolocation_country = "GB"
    if holiday_geolocation_country not in holiday_region_codes:
        holiday_geolocation_country = ""

    context = {
        'user_bottles': user_bottles,
        'user_pledges': user_pledges,
        'bottles_without_pledges': bottles_without_pledges,
        'reviewable_pledges': reviewable_pledges,
        'supportable_pledges': supportable_pledges,
        'trusted_reviewable_pledges': trusted_reviewable_pledges,
        'recommendations': recommendations,
        'metrics': metrics,
        'holiday_country': holiday_country,
        'holiday_geolocation_country': holiday_geolocation_country,
        'holiday_regions': holiday_regions,
        'holiday_csrf_token': get_token(request),
    }

    return render(request, 'core/dashboard.html', context)


def _render_gin_guide(request, tasting_forms=None):
    query = request.GET.get("q", "").strip()[:80]
    flavor = request.GET.get("flavor", "").strip()
    style = request.GET.get("style", "").strip()
    shelf_only = request.GET.get("shelf") == "1"
    allowed_flavors = dict(FLAVOR_LABELS)
    if flavor not in allowed_flavors:
        flavor = ""
    if style not in STYLE_FILTERS:
        style = ""

    shelf_slugs = set()
    user_logs = {}
    if request.user.is_authenticated:
        shelf_slugs = set(
            GinShelfItem.objects.filter(user=request.user).values_list("gin_slug", flat=True)
        )
        for log in GinTastingLog.objects.filter(user=request.user):
            user_logs.setdefault(log.gin_slug, []).append(log)

    shared_ratings = {
        row["gin_slug"]: row
        for row in GinTastingLog.objects.filter(share_rating=True, rating__isnull=False)
        .values("gin_slug")
        .annotate(average=Avg("rating"), count=Count("id"))
    }
    selected_gins = []
    for source_gin in GIN_CATALOG:
        gin = dict(source_gin)
        gin["saved"] = gin["slug"] in shelf_slugs
        gin["my_logs"] = user_logs.get(gin["slug"], [])[:4]
        for log in gin["my_logs"]:
            log.rating_label = f"{log.rating:.1f}/5" if log.rating is not None else ""
        gin["tasting_form"] = (tasting_forms or {}).get(gin["slug"]) or GinTastingLogForm(
            prefix=gin["slug"]
        )
        gin["flavor_rows"] = [
            {
                "label": label,
                "score": gin["profile"].get(key, 0),
                "percent": gin["profile"].get(key, 0) * 20,
            }
            for key, label in FLAVOR_LABELS
        ]
        ratings = shared_ratings.get(gin["slug"], {})
        gin["community_average"] = ratings.get("average")
        gin["community_count"] = ratings.get("count", 0)
        gin["community_ready"] = gin["community_count"] >= 3
        if shelf_only and not gin["saved"]:
            continue
        if style and gin["style_filter"] != style:
            continue
        if flavor and gin["profile"].get(flavor, 0) < 3:
            continue
        searchable = " ".join((
            gin["name"], gin["maker"], gin["origin"], gin["style"],
            gin["notes"], gin["botanicals"],
        )).casefold()
        if query and query.casefold() not in searchable:
            continue
        selected_gins.append(gin)

    context = {
        "gins": selected_gins,
        "query": query,
        "selected_flavor": flavor,
        "selected_style": style,
        "flavors": FLAVOR_LABELS,
        "styles": STYLE_FILTERS,
        "shelf_only": shelf_only,
        "is_logged_in": request.user.is_authenticated,
        "tasting_forms": tasting_forms or {},
    }
    return render(request, "core/gin_guide.html", context)


def gin_discovery(request):
    return _render_gin_guide(request)


@login_required
@require_http_methods(["POST"])
def gin_shelf_update(request, slug):
    if slug not in GIN_BY_SLUG:
        raise Http404
    item_query = GinShelfItem.objects.filter(user=request.user, gin_slug=slug)
    if request.POST.get("action") == "remove":
        item_query.delete()
        messages.success(request, "Removed from your gin shelf.")
    else:
        GinShelfItem.objects.update_or_create(
            user=request.user,
            gin_slug=slug,
            defaults={"is_owned": request.POST.get("is_owned") == "on"},
        )
        messages.success(request, "Saved to your private gin shelf.")
    return redirect(reverse("core:gin_discovery") + "#" + slug)


@login_required
@require_http_methods(["POST"])
def gin_tasting_create(request, slug):
    if slug not in GIN_BY_SLUG:
        raise Http404
    form = GinTastingLogForm(request.POST)
    if form.is_valid():
        tasting = form.save(commit=False)
        tasting.user = request.user
        tasting.gin_slug = slug
        tasting.save()
        messages.success(request, "Your tasting is saved privately in your log.")
        return redirect(reverse("core:gin_discovery") + "#" + slug)
    messages.error(request, "Please correct the tasting log fields and try again.")
    return _render_gin_guide(request, tasting_forms={slug: form})


@login_required
@require_http_methods(["POST"])
def gin_tasting_delete(request, tasting_id):
    tasting = get_object_or_404(GinTastingLog, pk=tasting_id, user=request.user)
    slug = tasting.gin_slug
    tasting.delete()
    messages.success(request, "The tasting was removed from your private log.")
    return redirect(reverse("core:gin_discovery") + "#" + slug)


@login_required
def register_bottle(request):
    """Register a new bottle and redirect to pledge page"""
    form = BottleRegistrationForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        bottle_id = form.cleaned_data['bottle_id']
        with transaction.atomic():
            bottle = Bottle.objects.select_for_update().filter(bottle_id=bottle_id).first()
            if bottle is None:
                form.add_error('bottle_id', 'Invalid bottle ID.')
            elif bottle.registered:
                form.add_error('bottle_id', 'This bottle has already been registered.')
            else:
                bottle.registered = True
                bottle.registered_to = request.user
                bottle.registration_date = timezone.now()
                bottle.save(update_fields=['registered', 'registered_to', 'registration_date'])
                messages.success(request, 'Bottle registered successfully! Now make your pledge.')
                return redirect('core:submit_pledge', bottle_id=bottle.bottle_id)

    return render(request, 'core/register_bottle.html', {'form': form})


@login_required
def submit_pledge(request, bottle_id):
    """Run the consent-based readiness gate before trusted review."""
    bottle = get_object_or_404(Bottle, bottle_id=bottle_id, registered_to=request.user)

    if KarmaPledge.objects.filter(user=request.user, bottle=bottle).exists():
        if request.method == 'POST':
            messages.error(request, 'You have already submitted a pledge for this bottle.')
        return redirect('core:dashboard')

    form = PledgeSubmissionForm(request.POST or None)
    readiness_feedback = ""
    readiness_concerns = []
    if request.method == 'POST' and form.is_valid():
        if not settings.AI_ENABLED:
            form.add_error(
                None,
                "Automated pledge-readiness review is unavailable on this site.",
            )
        elif not form.cleaned_data["ai_consent"]:
            form.add_error(
                "ai_consent",
                "Consent is required for the configured provider to review this draft.",
            )
        elif not _reserve_ai_request(
            request.user,
            settings.AI_PROVIDER,
            "pledge_readiness",
        ):
            form.add_error(
                None,
                "The AI review limit has been reached. Try again later.",
            )
        else:
            try:
                readiness = assess_pledge_readiness(
                    form.cleaned_data["pledge_text"],
                    form.cleaned_data["impact_plan"],
                )
            except AIServiceError:
                logger.warning(
                    "Pledge readiness provider request failed (%s).",
                    settings.AI_PROVIDER,
                )
                # Keep the readiness gate intact by routing this draft to a
                # trusted reviewer for both readiness and trust review.
                pledge = form.save(commit=False)
                pledge.user = request.user
                pledge.bottle = bottle
                pledge.impact_type = PledgeClassificationService.classify_impact_type(
                    pledge.impact_plan
                )
                pledge.status = "needs_trusted_review"
                pledge.readiness_feedback = ""
                pledge.readiness_concerns = []
                pledge.readiness_checked_at = None
                try:
                    with transaction.atomic():
                        pledge.save()
                except IntegrityError:
                    messages.error(
                        request,
                        "You have already submitted a pledge for this bottle.",
                    )
                    return redirect("core:dashboard")
                messages.success(
                    request,
                    "Your pledge was saved and is awaiting manual readiness "
                    "and trusted review by an authorized reviewer.",
                )
                return redirect("core:dashboard")
            else:
                readiness_feedback = readiness["feedback"]
                readiness_concerns = readiness["concerns"]
                if not readiness["ready"]:
                    form.add_error(
                        None,
                        "Revise your draft using the suggestions below, then submit it again.",
                    )
                else:
                    pledge = form.save(commit=False)
                    pledge.user = request.user
                    pledge.bottle = bottle
                    pledge.impact_type = PledgeClassificationService.classify_impact_type(
                        pledge.impact_plan
                    )
                    pledge.status = 'needs_trusted_review'
                    pledge.readiness_feedback = readiness_feedback
                    pledge.readiness_concerns = readiness["concerns"]
                    pledge.readiness_checked_at = timezone.now()
                    try:
                        with transaction.atomic():
                            pledge.save()
                    except IntegrityError:
                        messages.error(
                            request,
                            'You have already submitted a pledge for this bottle.',
                        )
                        return redirect('core:dashboard')

                    messages.success(
                        request,
                        "The readiness check passed. Your pledge is awaiting "
                        "an authorized trusted review.",
                    )
                    return redirect('core:dashboard')

    return render(request, 'core/submit_pledge.html', {
        'bottle': bottle,
        'form': form,
        'readiness_feedback': readiness_feedback,
        'readiness_concerns': readiness_concerns,
        'ai_enabled': settings.AI_ENABLED,
        'ai_provider': settings.AI_PROVIDER,
    })


def _reserve_ai_request(user, provider, feature):
    """Atomically reserve a provider request against per-user and daily limits."""
    now = timezone.now()
    hour_start = now - timedelta(hours=1)
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=user.pk)
        user_request_count = AIUsageRecord.objects.filter(
            user=user,
            feature=feature,
            requested_at__gte=hour_start,
        ).count()
        provider_quota, _ = AIUsageDailyQuota.objects.get_or_create(
            provider=provider,
            usage_date=timezone.localdate(now),
        )
        provider_quota = AIUsageDailyQuota.objects.select_for_update().get(
            pk=provider_quota.pk
        )
        if (
            user_request_count >= settings.AI_REQUEST_LIMIT_PER_USER_HOUR
            or provider_quota.request_count
            >= settings.AI_REQUEST_LIMIT_PER_PROVIDER_DAY
        ):
            return False
        provider_quota.request_count += 1
        provider_quota.save(update_fields=["request_count"])
        AIUsageRecord.objects.create(
            user=user,
            provider=provider,
            feature=feature,
            requested_at=now,
        )
    return True


@login_required
@require_http_methods(["POST"])
def ai_pledge_coach(request):
    """Provide optional, consent-based writing feedback without saving pledge text."""
    if not settings.AI_ENABLED:
        return JsonResponse(
            {"error": "AI assistance is not enabled on this site."},
            status=503,
        )
    if request.content_type != "application/json":
        return JsonResponse({"error": "Send a JSON request."}, status=415)

    try:
        content_length = int(request.META.get("CONTENT_LENGTH") or 0)
    except ValueError:
        return JsonResponse({"error": "Invalid request size."}, status=400)
    if content_length > 8192:
        return JsonResponse({"error": "Request is too large."}, status=413)

    try:
        request_body = request.body
    except RequestDataTooBig:
        return JsonResponse({"error": "Request is too large."}, status=413)
    if len(request_body) > 8192:
        return JsonResponse({"error": "Request is too large."}, status=413)
    try:
        payload = json.loads(request_body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"error": "Invalid JSON request."}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"error": "Invalid request data."}, status=400)

    form = PledgeCoachForm(payload)
    if not form.is_valid():
        return JsonResponse(
            {"errors": form.errors.get_json_data()},
            status=400,
        )

    provider = settings.AI_PROVIDER
    if not _reserve_ai_request(request.user, provider, "pledge_coach"):
        return JsonResponse(
            {"error": "The AI usage limit has been reached. Try again later."},
            status=429,
        )

    try:
        feedback = generate_pledge_coaching(
            form.cleaned_data["pledge_text"],
            form.cleaned_data["impact_plan"],
        )
    except AIServiceError:
        logger.warning("Pledge coach provider request failed (%s).", provider)
        return JsonResponse(
            {"error": "AI feedback is temporarily unavailable."},
            status=503,
        )

    return JsonResponse({"feedback": feedback})


@login_required
@require_http_methods(["GET", "POST"])
def validate_pledge(request, pledge_id):
    """Record the authorized reviewer gate or a community support vote."""
    pledge = get_object_or_404(KarmaPledge, id=pledge_id)

    if request.method == 'POST':
        # Lock the pledge while checking and recording a vote so concurrent
        # requests from the same account cannot count twice on databases that
        # support SELECT ... FOR UPDATE.
        with transaction.atomic():
            pledge = get_object_or_404(
                KarmaPledge.objects.select_for_update(),
                id=pledge_id
            )

            if request.user == pledge.user:
                messages.error(request, 'You cannot validate your own pledge.')
                return redirect('core:dashboard')

            if pledge.status == "needs_trusted_review":
                if not request.user.has_perm("core.review_trusted_pledge"):
                    raise PermissionDenied
                stage = "trusted_review"
            elif pledge.status in ("pending", "needs_review", "approved"):
                stage = "community"
            else:
                messages.error(request, 'This pledge is already closed for review.')
                return redirect('core:dashboard')

            if PledgeVote.objects.filter(pledge=pledge, voter=request.user).exists():
                messages.error(request, 'You have already validated this pledge.')
                return redirect('core:dashboard')

            approval_value = request.POST.get('approval')
            if approval_value not in ('true', 'false'):
                messages.error(request, 'Choose whether to approve or reject this pledge.')
                return redirect('core:dashboard')
            approval = approval_value == 'true'
            if pledge.status == "approved" and not approval:
                messages.error(
                    request,
                    "Approved pledges accept additional support votes only.",
                )
                return redirect('core:dashboard')

            comments = request.POST.get('comments', '')
            PledgeVote.objects.create(
                pledge=pledge,
                voter=request.user,
                approval=approval,
                stage=stage,
                comments=comments[:2000],
            )
            validations = list(pledge.validations or [])
            validations.append({
                'validator_id': request.user.id,
                'validator_username': request.user.username,
                'approval': approval,
                'stage': stage,
                'comments': comments[:2000],
                'timestamp': timezone.now().isoformat(),
            })
            pledge.validations = validations
            vote_counts = PledgeVote.objects.filter(pledge=pledge).aggregate(
                approvals=Count("pk", filter=Q(approval=True)),
                community_rejections=Count(
                    "pk",
                    filter=Q(stage="community", approval=False),
                ),
            )
            pledge.approvals = vote_counts["approvals"]

            if stage == "trusted_review":
                if approval:
                    pledge.status = "needs_review"
                    messages.success(
                        request,
                        "Trusted review passed. The pledge is now open for community review.",
                    )
                else:
                    pledge.status = "rejected"
                    messages.success(request, "Trusted review declined the pledge.")
            elif pledge.status == "approved":
                messages.success(
                    request,
                    "Community support recorded. Support does not change rebate eligibility "
                    "or amount.",
                )
            elif approval:
                pledge.status = "approved"
                messages.success(
                    request,
                    "All three initial review gates passed. The pledge is eligible for "
                    "rebate processing, but no rebate has been processed and this prototype "
                    "has no payment integration or defined rebate amount.",
                )
            else:
                messages.success(request, 'Community review recorded successfully.')
                if vote_counts["community_rejections"] >= 3:
                    pledge.status = "rejected"

            pledge.save(update_fields=['validations', 'approvals', 'status'])

        return redirect('core:dashboard')

    if request.user == pledge.user:
        messages.error(request, 'You cannot validate your own pledge.')
        return redirect('core:dashboard')
    if (
        pledge.status == "needs_trusted_review"
        and not request.user.has_perm("core.review_trusted_pledge")
    ):
        raise PermissionDenied

    context = {
        'pledge': pledge,
        'review_stage': (
            "trusted"
            if pledge.status == "needs_trusted_review"
            else "community"
        ),
        'has_voted': PledgeVote.objects.filter(
            pledge=pledge,
            voter=request.user,
        ).exists(),
        'community_support_count': PledgeVote.objects.filter(
            pledge=pledge,
            stage="community",
            approval=True,
        ).count(),
    }

    return render(request, 'core/validate_pledge.html', context)


def signup(request):
    if request.user.is_authenticated:
        return redirect('core:dashboard')
    form = SignupForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Account created. Sign in to continue.')
        return redirect('login')
    return render(request, 'registration/signup.html', {'form': form})


@login_required
def circle_list(request):
    circles = (
        CommunityCircle.objects.select_related("leader")
        .annotate(member_count=Count("members"))
        .order_by("name")
    )
    return render(request, 'core/circle_list.html', {'circles': circles})


@login_required
def circle_detail(request, circle_id):
    circle = get_object_or_404(
        CommunityCircle.objects.prefetch_related('members').select_related('leader'),
        id=circle_id,
    )
    members = list(circle.members.all())
    is_member = any(member.pk == request.user.pk for member in members)
    return render(request, 'core/circle_detail.html', {
        'circle': circle,
        'members': members,
        'is_member': is_member,
    })


@login_required
def circle_create(request):
    form = CommunityCircleForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        circle = form.save(commit=False)
        circle.leader = request.user
        circle.save()
        circle.members.add(request.user)
        messages.success(request, 'Community circle created.')
        return redirect('core:circle_detail', circle_id=circle.id)
    return render(request, 'core/circle_form.html', {'form': form})


@login_required
@require_http_methods(["POST"])
def circle_join(request, circle_id):
    circle = get_object_or_404(CommunityCircle, id=circle_id)
    circle.members.add(request.user)
    messages.success(request, f'Joined {circle.name}.')
    return redirect('core:circle_detail', circle_id=circle.id)


@login_required
@require_http_methods(["POST"])
def circle_leave(request, circle_id):
    circle = get_object_or_404(CommunityCircle, id=circle_id)
    if circle.leader_id == request.user.id:
        messages.error(request, 'The circle leader cannot leave while leading the circle.')
    else:
        circle.members.remove(request.user)
        messages.success(request, f'Left {circle.name}.')
    return redirect('core:circle_detail', circle_id=circle.id)


@require_GET
def api_movement_metrics(request):
    """Return the last stored aggregate without recalculating it."""
    metrics = MovementMetrics.objects.filter(pk=1).first()

    data = {
        "total_pledges": metrics.total_pledges if metrics else 0,
        "total_rebates": metrics.total_rebates if metrics else 0,
        "community_size": metrics.community_size if metrics else 0,
        "impact_stories": metrics.impact_stories if metrics else 0,
        "global_reach": metrics.global_reach if metrics else {},
        "last_updated": metrics.last_updated.isoformat() if metrics else None,
    }

    return JsonResponse(data)


@login_required
@require_GET
def api_holidays(request):
    """Return upcoming public holidays for a selected region without storing it."""
    country_code = request.GET.get("country", "").upper()
    if country_code not in HolidayCalendarService.supported_regions():
        return JsonResponse(
            {"error": "Select a supported country or region."},
            status=400,
        )

    start_date = timezone.localdate()
    requested_date = request.GET.get("today")
    if requested_date:
        try:
            local_date = date.fromisoformat(requested_date)
        except ValueError:
            return JsonResponse({"error": "Invalid local date."}, status=400)
        if abs((local_date - start_date).days) > 1:
            return JsonResponse({"error": "Invalid local date."}, status=400)
        start_date = local_date

    upcoming_holidays = HolidayCalendarService.upcoming_holidays(
        country_code,
        start_date,
    )
    for holiday in upcoming_holidays:
        holiday["art_direction"] = holiday_art_direction(country_code, holiday)

    return JsonResponse({
        "country": country_code,
        "country_name": country_display_name(country_code),
        "image_generation_available": is_image_generation_available(),
        "holidays": upcoming_holidays,
    })


@login_required
@require_GET
def api_goodwill(request):
    """Return cached public headlines for the selected country or global feed."""
    country_code = request.GET.get("country", "").strip().upper()
    if country_code and country_code not in HolidayCalendarService.supported_regions():
        return JsonResponse({"error": "Select a supported country or region."}, status=400)
    focus = (
        KarmaPledge.objects.filter(user=request.user)
        .values("impact_type")
        .annotate(pledge_count=Count("pk"))
        .order_by("-pledge_count", "impact_type")
        .values_list("impact_type", flat=True)
        .first()
        or ""
    )
    return JsonResponse(get_goodwill_digest(country_code, focus))


@login_required
@require_http_methods(["POST"])
def api_holiday_image(request):
    """Generate/cache decorative art for a validated upcoming public holiday."""
    if request.content_type != "application/json":
        return JsonResponse({"error": "Send a JSON request."}, status=415)

    try:
        content_length = int(request.META.get("CONTENT_LENGTH") or 0)
    except ValueError:
        return JsonResponse({"error": "Invalid request size."}, status=400)
    if content_length > 2048:
        return JsonResponse({"error": "Request is too large."}, status=413)
    try:
        request_body = request.body
    except RequestDataTooBig:
        return JsonResponse({"error": "Request is too large."}, status=413)
    if len(request_body) > 2048:
        return JsonResponse({"error": "Request is too large."}, status=413)
    try:
        payload = json.loads(request_body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"error": "Invalid JSON request."}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"error": "Invalid request data."}, status=400)

    country_value = payload.get("country")
    if not isinstance(country_value, str):
        return JsonResponse({"error": "Invalid holiday region."}, status=400)
    country_code = country_value.upper()
    if country_code not in HolidayCalendarService.supported_regions():
        return JsonResponse({"error": "Invalid holiday region."}, status=400)

    try:
        start_date = date.fromisoformat(payload.get("today", ""))
        holiday_date = date.fromisoformat(payload.get("holiday_date", ""))
    except (TypeError, ValueError):
        return JsonResponse({"error": "Invalid holiday date."}, status=400)
    if abs((start_date - timezone.localdate()).days) > 1:
        return JsonResponse({"error": "Invalid holiday date."}, status=400)

    holiday = next(
        (
            item
            for item in HolidayCalendarService.upcoming_holidays(
                country_code,
                start_date,
            )
            if item["date"] == holiday_date.isoformat()
        ),
        None,
    )
    if holiday is None:
        return JsonResponse({"error": "Holiday is not in the upcoming calendar."}, status=400)

    asset, status = get_or_generate_holiday_image(
        request.user,
        country_code,
        holiday,
    )
    if status == "ready":
        return JsonResponse({
            "status": "ready",
            "url": reverse("core:api_holiday_image_file", args=[asset.pk]),
        })
    if status == "pending":
        return JsonResponse({"status": "pending"}, status=202)
    if status == "rate-limited":
        return JsonResponse(
            {"error": "Holiday image generation is temporarily limited."},
            status=429,
        )
    return JsonResponse(
        {"error": "Holiday artwork is temporarily unavailable."},
        status=503,
    )


@login_required
@require_GET
def api_holiday_image_file(request, image_id):
    asset = get_object_or_404(HolidayImageCache, pk=image_id, status="ready")
    if asset.image_type not in {"image/jpeg", "image/png"} or not asset.image_file:
        raise Http404
    try:
        image_file = asset.image_file.open("rb")
    except OSError as exc:
        raise Http404 from exc

    response = FileResponse(image_file, content_type=asset.image_type)
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, max-age=86400"
    return response


@login_required
def upload_pdf(request):
    """Handle PDF uploads from users"""
    if request.method == 'POST':
        form = PDFUploadForm(request.POST, request.FILES)
        if form.is_valid():
            pdf_doc = form.save(commit=False)
            pdf_doc.user = request.user
            pdf_doc.save()
            messages.success(request, 'PDF uploaded successfully! It will be verified by our team.')
            return redirect('core:dashboard')
    else:
        form = PDFUploadForm()

    context = {'form': form}
    return render(request, 'core/upload_pdf.html', context)


@login_required
def download_pdf(request, pdf_id):
    """Download a PDF file"""
    pdf_doc = get_object_or_404(UserPDFDocument, id=pdf_id, user=request.user)

    if (
        pdf_doc.pdf_file
        and pdf_doc.pdf_file.storage.exists(pdf_doc.pdf_file.name)
    ):
        response = FileResponse(
            pdf_doc.pdf_file.open('rb'),
            content_type='application/pdf',
        )
        safe_title = "".join(
            character for character in pdf_doc.title
            if character.isalnum() or character in (" ", "-", "_")
        ).strip() or "document"
        response['Content-Disposition'] = f'attachment; filename="{safe_title}.pdf"'
        return response
    else:
        messages.error(request, 'The requested file does not exist.')
        return redirect('core:dashboard')


@login_required
def download_report(request, report_id):
    report = get_object_or_404(
        GeneratedReport,
        id=report_id,
        related_pledge__user=request.user,
    )
    if (
        not report.pdf_file
        or not report.pdf_file.storage.exists(report.pdf_file.name)
    ):
        messages.error(request, 'The requested report does not exist.')
        return redirect('core:dashboard')
    response = FileResponse(report.pdf_file.open('rb'), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{report.title[:80]}.pdf"'
    return response


def view_static_pdf(request, pdf_name):
    """Serve static PDF files (terms, guides, etc.)"""
    pdf_dir = (Path(settings.STATIC_ROOT) / 'pdfs').resolve()
    pdf_path = (pdf_dir / pdf_name).resolve()

    if pdf_path.is_relative_to(pdf_dir) and pdf_path.is_file():
        response = FileResponse(pdf_path.open('rb'), content_type='application/pdf')
        response['Content-Disposition'] = f'inline; filename="{pdf_path.name}"'
        return response
    return HttpResponse('PDF not found', status=404)


@login_required
@require_http_methods(["POST"])
def generate_impact_report(request, pledge_id=None):
    """Generate a PDF impact report"""
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    # Get pledge data if provided
    pledge = None
    if pledge_id:
        pledge = get_object_or_404(KarmaPledge, id=pledge_id, user=request.user)

    # Create a file-like buffer to receive PDF data
    buffer = BytesIO()

    # Create the PDF object, using the buffer as its "file"
    doc = SimpleDocTemplate(buffer, pagesize=letter)

    # Container for the 'Flowable' objects
    story = []

    # Add content to the PDF
    styles = getSampleStyleSheet()
    story.append(Paragraph("Renais Gin Impact Report", styles['Title']))
    story.append(Spacer(1, 12))

    if pledge:
        story.append(Paragraph(f"Pledge: {_escape_reportlab_text(pledge.pledge_text)}", styles['BodyText']))
        story.append(Spacer(1, 12))
        story.append(Paragraph(f"Impact Plan: {_escape_reportlab_text(pledge.impact_plan)}", styles['BodyText']))
    else:
        # Generate a general user report
        user_pledges = KarmaPledge.objects.filter(user=request.user)
        profile = getattr(request.user, 'userprofile', None)
        story.append(Paragraph(f"User: {_escape_reportlab_text(request.user.username)}", styles['BodyText']))
        story.append(Paragraph(f"Total Pledges: {user_pledges.count()}", styles['BodyText']))
        karma_score = profile.karma_score if profile else 0.0
        story.append(Paragraph(f"Karma Score: {karma_score}", styles['BodyText']))

    # Build PDF
    doc.build(story)

    # FileResponse sets the Content-Disposition header so that browsers
    # present the option to save the file
    buffer.seek(0)

    # Retain only pledge reports, which have an owner relation used by the
    # download endpoint. General reports are returned directly and not stored
    # as ownerless files that cannot be re-downloaded or privacy-scoped.
    if pledge:
        report = GeneratedReport.objects.create(
            report_type='impact',
            title=f"Impact Report for Pledge {pledge.submission_id}",
            related_pledge=pledge,
        )
        report.pdf_file.save(f'report_{report.id}.pdf', ContentFile(buffer.getvalue()))

    # Return the PDF as a response
    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="renais_impact_report.pdf"'
    response.write(buffer.getvalue())
    return response

def custom_404_view(request, exception):
    return render(request, 'core/404.html', status=404)

def custom_500_view(request):
    return render(request, 'core/500.html', status=500)
