from datetime import timedelta
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.db import transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from .models import AIUsageDailyQuota, AIUsageRecord, HolidayImageCache, MovementMetrics
from .tasks import prune_ai_usage_records, refresh_movement_metrics

User = get_user_model()


class BackgroundMaintenanceTaskTests(TestCase):
    def test_metrics_task_refreshes_the_stored_snapshot(self):
        task_result = refresh_movement_metrics()

        self.assertEqual(task_result, 1)
        self.assertTrue(MovementMetrics.objects.filter(pk=1).exists())

    @override_settings(AI_USAGE_LOG_RETENTION_DAYS=30)
    def test_usage_cleanup_removes_old_records_and_daily_counters(self):
        user = User.objects.create_user(
            username="retention-user",
            password="test-only-password",
        )
        today = timezone.localdate()
        old_date = today - timedelta(days=31)
        recent_date = today - timedelta(days=29)
        AIUsageRecord.objects.create(
            user=user,
            provider="ollama",
            feature="pledge_coach",
            requested_at=timezone.now() - timedelta(days=31),
        )
        recent_record = AIUsageRecord.objects.create(
            user=user,
            provider="ollama",
            feature="pledge_coach",
            requested_at=timezone.now() - timedelta(days=29),
        )
        AIUsageDailyQuota.objects.create(
            provider="ollama",
            usage_date=old_date,
            request_count=1,
        )
        recent_quota = AIUsageDailyQuota.objects.create(
            provider="ollama",
            usage_date=recent_date,
            request_count=1,
        )

        deleted_count = prune_ai_usage_records()

        self.assertEqual(deleted_count, 2)
        cutoff = timezone.now() - timedelta(days=30)
        self.assertFalse(
            AIUsageRecord.objects.filter(requested_at__lt=cutoff).exists()
        )
        self.assertTrue(
            AIUsageRecord.objects.filter(pk=recent_record.pk).exists()
        )
        self.assertFalse(
            AIUsageDailyQuota.objects.filter(usage_date=old_date).exists()
        )
        self.assertTrue(
            AIUsageDailyQuota.objects.filter(pk=recent_quota.pk).exists()
        )


class HolidayImageCleanupRollbackTests(TransactionTestCase):
    @override_settings(HOLIDAY_IMAGE_RETENTION_DAYS=120)
    def test_expired_holiday_image_file_is_removed_after_cleanup_commits(self):
        with TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                image = HolidayImageCache(cache_key="a" * 64)
                image.image_file.save(
                    "expired.png",
                    ContentFile(b"test image bytes"),
                    save=False,
                )
                image.save()
                image_name = image.image_file.name
                storage = image.image_file.storage
                HolidayImageCache.objects.filter(pk=image.pk).update(
                    updated_at=timezone.now() - timedelta(days=121)
                )

                deleted_count = prune_ai_usage_records()

                self.assertEqual(deleted_count, 1)
                self.assertFalse(HolidayImageCache.objects.filter(pk=image.pk).exists())
                self.assertFalse(storage.exists(image_name))

    @override_settings(HOLIDAY_IMAGE_RETENTION_DAYS=120)
    def test_rolled_back_holiday_image_cleanup_preserves_the_stored_file(self):
        with TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                image = HolidayImageCache(cache_key="b" * 64)
                image.image_file.save(
                    "rollback.png",
                    ContentFile(b"test image bytes"),
                    save=False,
                )
                image.save()
                image_name = image.image_file.name
                storage = image.image_file.storage
                image_pk = image.pk
                HolidayImageCache.objects.filter(pk=image.pk).update(
                    updated_at=timezone.now() - timedelta(days=121)
                )

                with self.assertRaisesRegex(RuntimeError, "force rollback"):
                    with transaction.atomic():
                        prune_ai_usage_records()
                        raise RuntimeError("force rollback")

                self.assertTrue(HolidayImageCache.objects.filter(pk=image_pk).exists())
                self.assertTrue(storage.exists(image_name))
