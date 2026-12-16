import hashlib
import json
from io import BytesIO
from decimal import Decimal
from pathlib import PurePosixPath
from uuid import uuid4

import qrcode
from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator
from django.utils import timezone


class UserProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    karma_score = models.FloatField(default=0.0)
    country = models.CharField(max_length=100, blank=True)
    impact_history = models.JSONField(default=list)
    preferences = models.JSONField(default=dict)

    def __str__(self):
        return f"{self.user.username} Profile"


class Bottle(models.Model):
    bottle_id = models.CharField(max_length=100, unique=True)
    batch_id = models.CharField(max_length=100)
    production_date = models.DateField()
    terroir_data = models.JSONField(default=dict)  # This stores the terroir information
    registered = models.BooleanField(default=False)
    registered_to = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    registration_date = models.DateTimeField(null=True, blank=True)
    qr_code = models.ImageField(upload_to='qr_codes/', null=True, blank=True)

    def generate_qr_code(self):
        bottle_data = {
            'bottle_id': self.bottle_id,
            'batch_id': self.batch_id,
            'production_date': self.production_date.isoformat(),
            'terroir_data': self.terroir_data
        }

        # Create QR code
        qr = qrcode.QRCode(version=1, box_size=10, border=5)
        qr.add_data(json.dumps(bottle_data))
        qr.make(fit=True)

        img = qr.make_image(fill='black', back_color='white')

        # Save to memory
        buffer = BytesIO()
        img.save(buffer, format='PNG')

        # Save to ImageField
        self.qr_code.save(
            f'{self.bottle_id}.png',
            ContentFile(buffer.getvalue()),
            save=False
        )

    def save(self, *args, **kwargs):
        if not self.qr_code:
            self.generate_qr_code()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Bottle {self.bottle_id}"


class GinShelfItem(models.Model):
    """A private bottle shelf entry pointing to a curated catalog slug."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="gin_shelf")
    gin_slug = models.SlugField(max_length=80)
    is_owned = models.BooleanField(default=False)
    saved_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("gin_slug",)
        constraints = [
            models.UniqueConstraint(
                fields=("user", "gin_slug"),
                name="unique_user_gin_shelf_item",
            ),
        ]

    def __str__(self):
        return f"{self.user.username}'s gin shelf: {self.gin_slug}"


class GinTastingLog(models.Model):
    """A user's private tasting entry; only opted-in scores are aggregated."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="gin_tastings")
    gin_slug = models.SlugField(max_length=80)
    rating = models.DecimalField(
        max_digits=2,
        decimal_places=1,
        blank=True,
        null=True,
        validators=(MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("5"))),
    )
    tasting_notes = models.CharField(max_length=1000, blank=True)
    tonic = models.CharField(max_length=100, blank=True)
    garnish = models.CharField(max_length=100, blank=True)
    favorite_serve = models.CharField(max_length=120, blank=True)
    tasted_on = models.DateField(default=timezone.localdate)
    share_rating = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-tasted_on", "-created_at")
        indexes = [models.Index(fields=("gin_slug", "share_rating"), name="gin_tasting_share_idx")]

    def __str__(self):
        return f"{self.user.username}'s tasting of {self.gin_slug}"


class KarmaPledge(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('needs_trusted_review', 'Needs Trusted Review'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('needs_review', 'Needs Review'),
    ]

    IMPACT_CHOICES = [
        ('environmental', 'Environmental'),
        ('community', 'Community'),
        ('education', 'Education'),
        ('other', 'Other'),
    ]

    submission_id = models.CharField(max_length=100, unique=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    bottle = models.ForeignKey(Bottle, on_delete=models.CASCADE)
    pledge_text = models.TextField()
    impact_plan = models.TextField()
    impact_type = models.CharField(max_length=20, choices=IMPACT_CHOICES, default='other')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    approvals = models.IntegerField(default=0)
    validations = models.JSONField(default=list)
    timestamp = models.DateTimeField(auto_now_add=True)
    rebate_processed = models.BooleanField(default=False)
    readiness_feedback = models.TextField(blank=True)
    readiness_concerns = models.JSONField(default=list)
    readiness_checked_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        permissions = [
            (
                "review_trusted_pledge",
                "Can perform the trusted review stage for pledges",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'bottle'],
                name='unique_pledge_per_user_bottle',
            )
        ]
        indexes = [
            models.Index(fields=["timestamp"], name="pledge_timestamp_idx"),
            models.Index(
                fields=["status", "timestamp"],
                name="pledge_status_time_idx",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self.submission_id:
            self.submission_id = hashlib.sha256(
                f"{self.user_id}:{self.bottle_id}:{uuid4()}".encode()
            ).hexdigest()[:16]
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Pledge {self.submission_id} by {self.user.username}"


class PledgeVote(models.Model):
    STAGE_CHOICES = [
        ("trusted_review", "Trusted review"),
        ("community", "Community review"),
    ]

    pledge = models.ForeignKey(
        KarmaPledge,
        on_delete=models.CASCADE,
        related_name='votes',
    )
    voter = models.ForeignKey(User, on_delete=models.CASCADE, related_name='pledge_votes')
    approval = models.BooleanField()
    stage = models.CharField(
        max_length=20,
        choices=STAGE_CHOICES,
        default="community",
    )
    comments = models.TextField(blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['pledge', 'voter'],
                name='unique_vote_per_pledge_voter',
            )
        ]

    def __str__(self):
        vote = 'approved' if self.approval else 'rejected'
        return f"{self.voter.username} {vote} {self.pledge.submission_id}"


class CommunityCircle(models.Model):
    name = models.CharField(max_length=100)
    leader = models.ForeignKey(User, on_delete=models.CASCADE, related_name='led_circles')
    members = models.ManyToManyField(User, related_name='community_circles')
    location = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} - {self.location}"


class MovementMetrics(models.Model):
    total_pledges = models.IntegerField(default=0)
    total_rebates = models.IntegerField(default=0)
    community_size = models.IntegerField(default=0)
    impact_stories = models.IntegerField(default=0)
    global_reach = models.JSONField(default=dict)
    last_updated = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "Movement Metrics"

    def __str__(self):
        return f"Movement Metrics - {self.last_updated}"


class AIUsageRecord(models.Model):
    PROVIDER_CHOICES = [
        ("ollama", "Ollama"),
        ("cloudflare", "Cloudflare Workers AI"),
        ("local", "Local Stable Diffusion"),
    ]
    FEATURE_CHOICES = [
        ("pledge_coach", "Pledge coach"),
        ("pledge_readiness", "Pledge readiness review"),
        ("holiday_image", "Holiday image"),
    ]

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="ai_usage_records",
    )
    provider = models.CharField(max_length=16, choices=PROVIDER_CHOICES)
    feature = models.CharField(max_length=32, choices=FEATURE_CHOICES)
    requested_at = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [
            models.Index(
                fields=["user", "requested_at"],
                name="ai_usage_user_time_idx",
            ),
            models.Index(
                fields=["provider", "requested_at"],
                name="ai_usage_provider_time_idx",
            ),
        ]


class AIUsageDailyQuota(models.Model):
    provider = models.CharField(
        max_length=16,
        choices=AIUsageRecord.PROVIDER_CHOICES,
    )
    usage_date = models.DateField()
    request_count = models.PositiveIntegerField(default=0)
    image_request_count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "usage_date"],
                name="ai_usage_provider_day_unique",
            ),
        ]


class HolidayImageCache(models.Model):
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("ready", "Ready"),
        ("failed", "Failed"),
    ]

    cache_key = models.CharField(max_length=64, unique=True)
    status = models.CharField(
        max_length=12,
        choices=STATUS_CHOICES,
        default="pending",
    )
    image_file = models.FileField(upload_to="holiday_images/", blank=True)
    image_type = models.CharField(max_length=32, blank=True)
    provider = models.CharField(max_length=16, blank=True)
    retry_after = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


def user_pdf_upload_path(instance, filename):
    safe_filename = PurePosixPath(filename.replace("\\", "/")).name
    return PurePosixPath(
        "pdfs",
        "user_uploads",
        str(instance.user_id),
        safe_filename,
    ).as_posix()


def report_pdf_upload_path(instance, filename):
    date_path = timezone.now().strftime('%Y/%m')
    safe_filename = PurePosixPath(filename.replace("\\", "/")).name
    return PurePosixPath(
        "pdfs",
        "generated_reports",
        date_path,
        safe_filename,
    ).as_posix()


class UserPDFDocument(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    pdf_file = models.FileField(upload_to=user_pdf_upload_path)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    is_verified = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.title} - {self.user.username}"


class GeneratedReport(models.Model):
    REPORT_TYPES = [
        ('impact', 'Impact Report'),
        ('karma', 'Karma Report'),
        ('community', 'Community Report'),
    ]

    report_type = models.CharField(max_length=20, choices=REPORT_TYPES)
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    pdf_file = models.FileField(upload_to=report_pdf_upload_path)
    generated_at = models.DateTimeField(auto_now_add=True)
    related_pledge = models.ForeignKey('KarmaPledge', on_delete=models.SET_NULL, null=True, blank=True)

    def __str__(self):
        return f"{self.get_report_type_display()} - {self.title}"


class AlexaAuthorizationCode(models.Model):
    """Short-lived, single-use authorization code issued to the Alexa service."""

    code_hash = models.CharField(max_length=64, unique=True)
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="alexa_authorization_codes"
    )
    client_id = models.CharField(max_length=100)
    redirect_uri = models.URLField(max_length=2048)
    code_challenge = models.CharField(max_length=128)
    code_challenge_method = models.CharField(max_length=10, default="S256")
    scope = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["user", "expires_at"], name="alexa_code_user_exp_idx"),
            models.Index(fields=["expires_at"], name="alexa_code_exp_idx"),
        ]


class AlexaToken(models.Model):
    """Hashed access and refresh tokens for an individual user's Alexa link."""

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="alexa_tokens"
    )
    client_id = models.CharField(max_length=100)
    access_token_hash = models.CharField(max_length=64, unique=True)
    refresh_token_hash = models.CharField(max_length=64, unique=True)
    scope = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    access_expires_at = models.DateTimeField()
    refresh_expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["user", "revoked_at"], name="alexa_token_user_rev_idx"),
            models.Index(fields=["access_expires_at"], name="alexa_token_access_exp_idx"),
            models.Index(fields=["refresh_expires_at"], name="alexa_token_refresh_exp_idx"),
        ]
