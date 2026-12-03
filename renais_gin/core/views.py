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
from django.core.exceptions import RequestDataTooBig
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.db.models import Count, Exists, OuterRef, Q
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from .ai import AIServiceError, generate_pledge_coaching
from .forms import (
    BottleRegistrationForm,
    CommunityCircleForm,
    PDFUploadForm,
    PledgeCoachForm,
    PledgeSubmissionForm,
    SignupForm,
)
from .models import (
    AIUsageDailyQuota,
    AIUsageRecord,
    Bottle,
    CommunityCircle,
    GeneratedReport,
    KarmaPledge,
    MovementMetrics,
    PledgeVote,
    HolidayImageCache,
    UserProfile,
    UserPDFDocument,
)
from .holiday_images import (
    country_display_name,
    get_or_generate_holiday_image,
    holiday_art_direction,
    is_image_generation_available,
)
from .services import (
    HolidayCalendarService,
    MovementMetricsService,
    PersonalizationService,
    PledgeClassificationService,
)

logger = logging.getLogger(__name__)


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
    user_pledges = KarmaPledge.objects.filter(user=request.user).select_related('bottle')
    review_exists = PledgeVote.objects.filter(
        pledge_id=OuterRef("pk"),
        voter=request.user,
    )
    reviewable_pledges = (
        KarmaPledge.objects.filter(status__in=("pending", "needs_review"))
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
        'recommendations': recommendations,
        'metrics': metrics,
        'holiday_country': holiday_country,
        'holiday_geolocation_country': holiday_geolocation_country,
        'holiday_regions': holiday_regions,
        'holiday_csrf_token': get_token(request),
    }

    return render(request, 'core/dashboard.html', context)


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
    """Submit a karma pledge for a bottle"""
    bottle = get_object_or_404(Bottle, bottle_id=bottle_id, registered_to=request.user)

    if KarmaPledge.objects.filter(user=request.user, bottle=bottle).exists():
        if request.method == 'POST':
            messages.error(request, 'You have already submitted a pledge for this bottle.')
        return redirect('core:dashboard')

    form = PledgeSubmissionForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        pledge = form.save(commit=False)
        pledge.user = request.user
        pledge.bottle = bottle
        pledge.impact_type = PledgeClassificationService.classify_impact_type(
            pledge.impact_plan
        )
        pledge.status = 'needs_review'
        try:
            with transaction.atomic():
                pledge.save()
        except IntegrityError:
            messages.error(request, 'You have already submitted a pledge for this bottle.')
            return redirect('core:dashboard')

        messages.success(request, 'Pledge submitted successfully! It will now be reviewed by the community.')
        return redirect('core:dashboard')

    return render(request, 'core/submit_pledge.html', {
        'bottle': bottle,
        'form': form,
        'ai_enabled': settings.AI_ENABLED,
        'ai_provider': settings.AI_PROVIDER,
    })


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

    now = timezone.now()
    hour_start = now - timedelta(hours=1)
    provider = settings.AI_PROVIDER
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=request.user.pk)
        user_request_count = AIUsageRecord.objects.filter(
            user=request.user,
            feature="pledge_coach",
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
            return JsonResponse(
                {"error": "The AI usage limit has been reached. Try again later."},
                status=429,
            )
        provider_quota.request_count += 1
        provider_quota.save(update_fields=["request_count"])
        AIUsageRecord.objects.create(
            user=request.user,
            provider=provider,
            feature="pledge_coach",
            requested_at=now,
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
    """Record one independent community review per account."""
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

            if pledge.status in ('approved', 'rejected'):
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

            comments = request.POST.get('comments', '')
            PledgeVote.objects.create(
                pledge=pledge,
                voter=request.user,
                approval=approval,
                comments=comments[:2000],
            )
            validations = list(pledge.validations or [])
            validations.append({
                'validator_id': request.user.id,
                'validator_username': request.user.username,
                'approval': approval,
                'comments': comments[:2000],
                'timestamp': timezone.now().isoformat(),
            })
            pledge.validations = validations
            vote_counts = PledgeVote.objects.filter(pledge=pledge).aggregate(
                approvals=Count("pk", filter=Q(approval=True)),
                rejections=Count("pk", filter=Q(approval=False)),
            )
            approval_count = vote_counts["approvals"]
            pledge.approvals = approval_count

            if approval_count >= 3:
                pledge.status = 'approved'
                messages.success(
                    request,
                    'Pledge approved by the community. No rebate has been processed; '
                    'this prototype has no payment integration.'
                )
            else:
                messages.success(request, 'Validation recorded successfully.')
            if vote_counts["rejections"] >= 3:
                pledge.status = 'rejected'

            pledge.save(update_fields=['validations', 'approvals', 'status'])

        return redirect('core:dashboard')

    if request.user == pledge.user:
        messages.error(request, 'You cannot validate your own pledge.')
        return redirect('core:dashboard')

    context = {
        'pledge': pledge,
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
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer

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
    response['Content-Disposition'] = f'attachment; filename="renais_impact_report.pdf"'
    response.write(buffer.getvalue())
    return response

def custom_404_view(request, exception):
    return render(request, 'core/404.html', status=404)

def custom_500_view(request):
    return render(request, 'core/500.html', status=500)
