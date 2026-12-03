from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from .models import AIUsageDailyQuota, AIUsageRecord, HolidayImageCache
from .services import MovementMetricsService


@shared_task
def refresh_movement_metrics():
    """Refresh the public metrics snapshot without making external requests."""
    metrics = MovementMetricsService.update_metrics()
    return metrics.pk


@shared_task
def prune_ai_usage_records():
    """Delete expired AI metadata and cached holiday artwork."""
    cutoff = timezone.now() - timedelta(days=settings.AI_USAGE_LOG_RETENTION_DAYS)
    deleted_count, _ = AIUsageRecord.objects.filter(requested_at__lt=cutoff).delete()
    deleted_quota_count, _ = AIUsageDailyQuota.objects.filter(
        usage_date__lt=timezone.localdate(cutoff)
    ).delete()
    image_cutoff = timezone.now() - timedelta(
        days=settings.HOLIDAY_IMAGE_RETENTION_DAYS
    )
    expired_images = HolidayImageCache.objects.filter(updated_at__lt=image_cutoff)
    for image in expired_images.iterator():
        if image.image_file:
            image.image_file.delete(save=False)
    deleted_image_count, _ = expired_images.delete()
    return deleted_count + deleted_quota_count + deleted_image_count
