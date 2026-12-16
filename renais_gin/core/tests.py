import base64
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from io import StringIO
from tempfile import TemporaryDirectory
from threading import Barrier
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.db import IntegrityError, close_old_connections, connection, transaction
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .ai import AIServiceError
from .forms import PDFUploadForm, PledgeSubmissionForm
from .holiday_images import (
    HolidayImageError,
    _build_prompt,
    _claim_cache_entry,
    _generate_cloudflare_image,
    _reserve_user_request,
)
from .models import (
    AIUsageDailyQuota,
    AIUsageRecord,
    Bottle,
    CommunityCircle,
    GeneratedReport,
    HolidayImageCache,
    KarmaPledge,
    MovementMetrics,
    PledgeVote,
    UserPDFDocument,
    report_pdf_upload_path,
    user_pdf_upload_path,
)
from .services import (
    HolidayCalendarService,
    PersonalizationService,
    StoryCurationService,
)
from .views import _escape_reportlab_text

User = get_user_model()


class HolidayCalendarTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="holiday-user",
            password="test-only-password",
        )

    def test_country_names_and_region_codes_resolve_to_supported_codes(self):
        self.assertEqual(HolidayCalendarService.country_code_for("France"), "FR")
        self.assertEqual(HolidayCalendarService.country_code_for("au"), "AU")
        self.assertEqual(HolidayCalendarService.country_code_for("not a country"), "")

    def test_upcoming_holidays_include_year_boundary_and_hemisphere_seasons(self):
        holidays = HolidayCalendarService.upcoming_holidays(
            "US",
            date(2026, 12, 30),
            days=2,
        )

        self.assertEqual(holidays[0]["date"], "2027-01-01")
        self.assertEqual(holidays[0]["season"], "new-year")
        self.assertEqual(
            HolidayCalendarService._season_for(
                "AU",
                date(2026, 12, 25),
                "Christmas Day",
            ),
            "summer",
        )
        self.assertEqual(
            HolidayCalendarService._season_for(
                "GB",
                date(2026, 12, 25),
                "Christmas Day",
            ),
            "winter",
        )

    def test_holiday_endpoint_requires_auth_and_rejects_invalid_input(self):
        url = reverse("core:api_holidays")
        self.assertEqual(self.client.get(url).status_code, 302)

        self.client.force_login(self.user)
        invalid_region = self.client.get(url, {"country": "ZZ"})
        invalid_date = self.client.get(
            url,
            {"country": "US", "today": "not-a-date"},
        )
        distant_date = self.client.get(
            url,
            {
                "country": "US",
                "today": (timezone.localdate() + timedelta(days=2)).isoformat(),
            },
        )

        self.assertEqual(invalid_region.status_code, 400)
        self.assertEqual(invalid_date.status_code, 400)
        self.assertEqual(distant_date.status_code, 400)

    @override_settings(HOLIDAY_IMAGE_PROVIDER="disabled")
    def test_holiday_endpoint_returns_region_art_direction_and_provider_status(self):
        self.client.force_login(self.user)
        response = self.client.get(
            reverse("core:api_holidays"),
            {
                "country": "US",
                "today": timezone.localdate().isoformat(),
            },
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["country"], "US")
        self.assertEqual(data["country_name"], "United States")
        self.assertFalse(data["image_generation_available"])
        self.assertLessEqual(len(data["holidays"]), 3)
        self.assertTrue(data["holidays"])
        direction = data["holidays"][0]["art_direction"]
        self.assertEqual(direction["country_name"], "United States")
        self.assertIn("goodwill", direction)
        self.assertIn("local_cue", direction)

    @override_settings(
        HOLIDAY_IMAGE_PROVIDER="local",
        HOLIDAY_IMAGE_LOCAL_URL="http://127.0.0.1:7860",
    )
    def test_holiday_endpoint_reports_configured_local_image_generation(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("core:api_holidays"),
            {
                "country": "US",
                "today": timezone.localdate().isoformat(),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["image_generation_available"])

    def test_dashboard_handles_users_without_a_profile(self):
        self.user.userprofile.delete()
        self.client.force_login(self.user)

        response = self.client.get(reverse("core:dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["holiday_country"], "")
        self.assertEqual(response.context["holiday_geolocation_country"], "")

    def test_dashboard_uses_supported_cloudflare_country_header(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("core:dashboard"),
            HTTP_CF_IPCOUNTRY="GB",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["holiday_geolocation_country"],
            "GB",
        )
        self.assertContains(response, 'data-geolocation-country="GB"')

    def test_dashboard_country_options_are_named_and_alphabetical(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("core:dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            '<option value="EH">Western Sahara</option>',
        )
        options = response.context["holiday_regions"]
        region_codes = [code for code, _ in options]
        region_names = [name for _, name in options]
        self.assertEqual(region_names, sorted(region_names, key=str.casefold))
        self.assertEqual(
            len(region_names),
            len({name.casefold() for name in region_names}),
        )
        self.assertIn("GB", region_codes)
        self.assertNotIn("UK", region_codes)
        self.assertIn(
            ("CD", "Democratic Republic of the Congo"),
            options,
        )
        self.assertIn(("CG", "Republic of the Congo"), options)
        self.assertIn(
            ("FM", "Federated States of Micronesia"),
            options,
        )

    def test_dashboard_normalizes_legacy_uk_profile_to_iso_code(self):
        self.user.userprofile.country = "UK"
        self.user.userprofile.save(update_fields=["country"])
        self.client.force_login(self.user)

        response = self.client.get(reverse("core:dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["holiday_country"], "GB")

    def test_dashboard_ignores_unknown_cloudflare_country_header(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("core:dashboard"),
            HTTP_CF_IPCOUNTRY="T1",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["holiday_geolocation_country"], "")


class HolidayImageApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="holiday-image-user",
            password="test-only-password",
        )
        self.url = reverse("core:api_holiday_image")
        self.today = timezone.localdate()
        self.holiday = HolidayCalendarService.upcoming_holidays(
            "US",
            self.today,
        )[0]
        self.payload = {
            "country": "US",
            "today": self.today.isoformat(),
            "holiday_date": self.holiday["date"],
        }

    def test_artwork_prompt_reflects_holiday_goodwill_and_country(self):
        christmas_prompt = _build_prompt(
            "PH",
            {"name": "Christmas Day", "season": "summer"},
        )
        diwali_prompt = _build_prompt(
            "IN",
            {"name": "Diwali", "season": "autumn"},
        )
        boxing_day_prompt = _build_prompt(
            "UK",
            {"name": "Boxing Day", "season": "winter"},
        )
        us_christmas_prompt = _build_prompt(
            "US",
            {"name": "Christmas Day", "season": "winter"},
        )
        mlk_prompt = _build_prompt(
            "US",
            {"name": "Martin Luther King Jr. Day", "season": "winter"},
        )

        self.assertIn("Philippines", christmas_prompt)
        self.assertIn("photorealistic editorial photograph", christmas_prompt)
        self.assertIn("peace, generosity, compassion", christmas_prompt)
        self.assertIn("parol star lanterns", christmas_prompt)
        self.assertIn(
            "Never make the sky, stars, moon, celestial effects, fireworks, or generic lights the main",
            christmas_prompt,
        )
        self.assertIn("No sky-only compositions", christmas_prompt)
        self.assertIn(
            "Make the holiday's defining object, activity, or gathering the central visual focus",
            christmas_prompt,
        )
        self.assertIn("do not assume snow or cold weather", christmas_prompt)
        self.assertIn("do not invent customs", christmas_prompt)
        self.assertIn("India", diwali_prompt)
        self.assertIn("light overcoming darkness", diwali_prompt)
        self.assertIn("diyas", diwali_prompt)
        self.assertIn("United Kingdom", boxing_day_prompt)
        self.assertIn("United States", us_christmas_prompt)
        self.assertIn("decorated evergreen tree", us_christmas_prompt)
        self.assertIn("civic action, dignity, service", mlk_prompt)
        self.assertIn("community service project", mlk_prompt)

    @override_settings(
        AI_CLOUDFLARE_ACCOUNT_ID="a" * 32,
        AI_CLOUDFLARE_API_TOKEN="test-token",
    )
    @patch("core.holiday_images.urlopen")
    def test_cloudflare_uses_flux2_klein_multipart_generation(
        self,
        mocked_urlopen,
    ):
        image_bytes = b"\xff\xd8\xffgenerated-image"
        image_data = base64.b64encode(image_bytes).decode("ascii")
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps({
            "success": True,
            "result": {"image": image_data},
        }).encode("utf-8")
        mocked_urlopen.return_value = response

        generated = _generate_cloudflare_image(
            "A grounded holiday gathering",
            "a" * 64,
        )

        self.assertEqual(generated, (image_bytes, "image/jpeg", "jpg"))
        request = mocked_urlopen.call_args.args[0]
        self.assertIn(
            "/@cf/black-forest-labs/flux-2-klein-4b",
            request.full_url,
        )
        content_type = next(
            value
            for name, value in request.headers.items()
            if name.lower() == "content-type"
        )
        self.assertTrue(content_type.startswith("multipart/form-data; boundary="))
        self.assertIn(b'name="prompt"\r\n\r\nA grounded holiday gathering', request.data)
        self.assertIn(b'name="width"\r\n\r\n1024', request.data)
        self.assertIn(b'name="height"\r\n\r\n768', request.data)
        self.assertIn(b'name="seed"\r\n\r\n2863311530', request.data)

    def post_image_request(self, client=None, payload=None):
        request_client = client or self.client
        return request_client.post(
            self.url,
            data=json.dumps(self.payload if payload is None else payload),
            content_type="application/json",
        )

    def test_image_api_requires_authentication_post_and_csrf(self):
        self.assertEqual(self.post_image_request().status_code, 302)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.url).status_code, 405)

        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)
        self.assertEqual(self.post_image_request(csrf_client).status_code, 403)

    @override_settings(HOLIDAY_IMAGE_PROVIDER="disabled")
    def test_disabled_image_generation_keeps_the_css_fallback_available(self):
        self.client.force_login(self.user)

        response = self.post_image_request()

        self.assertEqual(response.status_code, 503)
        self.assertEqual(HolidayImageCache.objects.count(), 0)
        self.assertEqual(AIUsageRecord.objects.count(), 0)

    @override_settings(
        HOLIDAY_IMAGE_PROVIDER="auto",
        AI_CLOUDFLARE_ACCOUNT_ID="a" * 32,
        AI_CLOUDFLARE_API_TOKEN="test-token",
        HOLIDAY_IMAGE_LOCAL_URL="http://127.0.0.1:7860",
    )
    @patch(
        "core.holiday_images._generate_cloudflare_image",
        side_effect=HolidayImageError("provider details stay private"),
    )
    @patch(
        "core.holiday_images._generate_local_image",
        return_value=(b"\xff\xd8\xffholiday-art", "image/jpeg", "jpg"),
    )
    def test_cloudflare_failure_uses_and_caches_local_art(
        self,
        generate_local,
        generate_cloudflare,
    ):
        self.client.force_login(self.user)
        with TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                response = self.post_image_request()

                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["status"], "ready")
                asset = HolidayImageCache.objects.get()
                self.assertEqual(asset.provider, "local")
                self.assertEqual(asset.status, "ready")
                self.assertEqual(AIUsageRecord.objects.get().feature, "holiday_image")
                self.assertEqual(
                    AIUsageDailyQuota.objects.get(provider="cloudflare").image_request_count,
                    1,
                )

                image_response = self.client.get(response.json()["url"])
                self.assertEqual(image_response.status_code, 200)
                self.assertEqual(
                    b"".join(image_response.streaming_content),
                    b"\xff\xd8\xffholiday-art",
                )
                cached_response = self.post_image_request()

        self.assertEqual(cached_response.status_code, 200)
        generate_cloudflare.assert_called_once()
        generate_local.assert_called_once()
        self.assertEqual(AIUsageRecord.objects.count(), 1)

    @override_settings(
        HOLIDAY_IMAGE_PROVIDER="auto",
        HOLIDAY_IMAGE_DAILY_LIMIT=0,
        AI_CLOUDFLARE_ACCOUNT_ID="a" * 32,
        AI_CLOUDFLARE_API_TOKEN="test-token",
        HOLIDAY_IMAGE_LOCAL_URL="http://127.0.0.1:7860",
    )
    @patch("core.holiday_images._generate_cloudflare_image")
    @patch(
        "core.holiday_images._generate_local_image",
        return_value=(b"\xff\xd8\xffholiday-art", "image/jpeg", "jpg"),
    )
    def test_cloudflare_daily_limit_uses_local_fallback(
        self,
        generate_local,
        generate_cloudflare,
    ):
        self.client.force_login(self.user)
        with TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                response = self.post_image_request()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(HolidayImageCache.objects.get().provider, "local")
        self.assertEqual(
            AIUsageDailyQuota.objects.get(provider="cloudflare").image_request_count,
            0,
        )
        generate_cloudflare.assert_not_called()
        generate_local.assert_called_once()

    @override_settings(
        HOLIDAY_IMAGE_PROVIDER="local",
        HOLIDAY_IMAGE_LOCAL_URL="http://127.0.0.1:7860",
        HOLIDAY_IMAGE_USER_HOURLY_LIMIT=0,
    )
    @patch("core.holiday_images._generate_local_image")
    def test_user_hourly_limit_blocks_image_generation(self, generate_local):
        self.client.force_login(self.user)

        response = self.post_image_request()

        self.assertEqual(response.status_code, 429)
        self.assertEqual(HolidayImageCache.objects.get().status, "failed")
        self.assertEqual(AIUsageRecord.objects.count(), 0)
        generate_local.assert_not_called()

    def test_image_api_rejects_non_calendar_holidays_before_generation(self):
        self.client.force_login(self.user)
        invalid_payload = {**self.payload, "holiday_date": "2099-01-01"}

        with patch("core.views.get_or_generate_holiday_image") as generate:
            response = self.post_image_request(payload=invalid_payload)

        self.assertEqual(response.status_code, 400)
        generate.assert_not_called()
        self.assertEqual(HolidayImageCache.objects.count(), 0)


class HolidayImageCleanupTests(TestCase):
    def test_expired_cached_artwork_file_and_row_are_removed(self):
        from .tasks import prune_ai_usage_records

        with TemporaryDirectory() as media_root:
            with override_settings(
                MEDIA_ROOT=media_root,
                HOLIDAY_IMAGE_RETENTION_DAYS=120,
                AI_USAGE_LOG_RETENTION_DAYS=30,
            ):
                asset = HolidayImageCache.objects.create(
                    cache_key="a" * 64,
                    status="ready",
                )
                asset.image_file.save(
                    "expired.jpg",
                    SimpleUploadedFile(
                        "expired.jpg",
                        b"\xff\xd8\xffholiday-art",
                        content_type="image/jpeg",
                    ),
                    save=True,
                )
                HolidayImageCache.objects.filter(pk=asset.pk).update(
                    updated_at=timezone.now() - timedelta(days=121)
                )
                image_name = asset.image_file.name

                with self.captureOnCommitCallbacks(execute=True):
                    prune_ai_usage_records()

                self.assertFalse(asset.image_file.storage.exists(image_name))
                self.assertFalse(
                    HolidayImageCache.objects.filter(pk=asset.pk).exists()
                )


class HolidayImageConcurrencyTests(TransactionTestCase):
    def test_parallel_user_reservations_respect_hourly_limit(self):
        user = User.objects.create_user(
            username="holiday-image-concurrent-user",
            password="test-only-password",
        )
        user_id = user.pk
        worker_count = 6
        start = Barrier(worker_count)

        def reserve():
            close_old_connections()
            try:
                worker_user = User.objects.get(pk=user_id)
                start.wait()
                record = _reserve_user_request(worker_user, "local")
                return record.pk if record else None
            finally:
                close_old_connections()

        with override_settings(HOLIDAY_IMAGE_USER_HOURLY_LIMIT=1):
            with ThreadPoolExecutor(max_workers=worker_count) as executor:
                results = list(executor.map(lambda _: reserve(), range(worker_count)))

        self.assertEqual(sum(record_id is not None for record_id in results), 1)
        self.assertEqual(
            AIUsageRecord.objects.filter(
                user_id=user_id,
                feature="holiday_image",
            ).count(),
            1,
        )

    def test_parallel_claims_create_one_pending_cache_entry(self):
        worker_count = 6
        start = Barrier(worker_count)
        cache_key = "a" * 64

        def claim():
            close_old_connections()
            try:
                start.wait()
                asset, status = _claim_cache_entry(cache_key)
                return asset.pk, status
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            results = list(executor.map(lambda _: claim(), range(worker_count)))

        self.assertEqual(len({asset_id for asset_id, _ in results}), 1)
        self.assertEqual(sum(status == "claimed" for _, status in results), 1)
        self.assertEqual(
            HolidayImageCache.objects.filter(cache_key=cache_key).count(),
            1,
        )


class PledgeReviewIntegrityTests(TestCase):
    def setUp(self):
        self.author = User.objects.create_user(
            username="pledge-author",
            password="test-only-password",
        )
        self.reviewers = [
            User.objects.create_user(
                username=f"reviewer-{index}",
                password="test-only-password",
            )
            for index in range(1, 5)
        ]
        self.bottle = Bottle.objects.create(
            bottle_id="TEST-BOTTLE-001",
            batch_id="TEST-BATCH",
            production_date=date(2026, 1, 1),
            terroir_data={"region": "test"},
            registered=True,
            registered_to=self.author,
        )

    @override_settings(AI_ENABLED=True, AI_PROVIDER="ollama")
    @patch(
        "core.views.assess_pledge_readiness",
        return_value={
            "ready": True,
            "concerns": ["Double-check that the volunteer site has permission."],
            "feedback": "Clear enough for trusted human review.",
        },
    )
    def test_valid_pledge_passes_readiness_and_enters_trusted_review(
        self,
        assess_readiness,
    ):
        self.client.force_login(self.author)
        response = self.client.post(
            reverse("core:submit_pledge", args=[self.bottle.bottle_id]),
            {
                "pledge_text": "I intend to attend the neighborhood meeting next month.",
                "impact_plan": "I will show up and write down one practical change.",
                "ai_consent": "on",
            },
        )

        self.assertEqual(response.status_code, 302)
        pledge = KarmaPledge.objects.get(user=self.author, bottle=self.bottle)
        self.assertEqual(pledge.status, "needs_trusted_review")
        self.assertEqual(pledge.approvals, 0)
        self.assertFalse(pledge.rebate_processed)
        self.assertEqual(
            pledge.readiness_concerns,
            ["Double-check that the volunteer site has permission."],
        )
        self.assertIsNotNone(pledge.readiness_checked_at)
        assess_readiness.assert_called_once()

    @override_settings(AI_ENABLED=True, AI_PROVIDER="ollama")
    @patch("core.views.assess_pledge_readiness")
    def test_missing_ai_consent_never_sends_or_saves_pledge(self, assess_readiness):
        self.client.force_login(self.author)
        response = self.client.post(
            reverse("core:submit_pledge", args=[self.bottle.bottle_id]),
            {
                "pledge_text": "I intend to attend the neighborhood meeting next month.",
                "impact_plan": "I will show up and write down one practical change.",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(KarmaPledge.objects.filter(user=self.author).exists())
        assess_readiness.assert_not_called()

    @override_settings(AI_ENABLED=True, AI_PROVIDER="ollama")
    @patch(
        "core.views.assess_pledge_readiness",
        return_value={
            "ready": False,
            "concerns": ["The plan does not explain who will benefit."],
            "feedback": "Name the action, timeframe, and intended beneficiary.",
        },
    )
    def test_readiness_failure_returns_actionable_feedback_without_submission(
        self,
        assess_readiness,
    ):
        self.client.force_login(self.author)
        response = self.client.post(
            reverse("core:submit_pledge", args=[self.bottle.bottle_id]),
            {
                "pledge_text": "I intend to attend the neighborhood meeting next month.",
                "impact_plan": "I will show up and write down one practical change.",
                "ai_consent": "on",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["readiness_feedback"],
            assess_readiness.return_value["feedback"],
        )
        self.assertContains(response, "Name the action, timeframe")
        self.assertContains(response, "The plan does not explain who will benefit.")
        self.assertFalse(KarmaPledge.objects.filter(user=self.author).exists())

    @override_settings(AI_ENABLED=False)
    def test_readiness_gate_fails_closed_when_ai_is_disabled(self):
        self.client.force_login(self.author)
        response = self.client.post(
            reverse("core:submit_pledge", args=[self.bottle.bottle_id]),
            {
                "pledge_text": "I intend to attend the neighborhood meeting next month.",
                "impact_plan": "I will show up and write down one practical change.",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(KarmaPledge.objects.filter(user=self.author).exists())
        self.assertContains(response, "Automated pledge-readiness review is unavailable")

    @override_settings(AI_ENABLED=True, AI_PROVIDER="ollama")
    @patch(
        "core.views.assess_pledge_readiness",
        side_effect=AIServiceError("provider internals must not be shown"),
    )
    def test_readiness_provider_failure_routes_pledge_to_manual_trusted_review(
        self,
        assess_readiness,
    ):
        self.client.force_login(self.author)
        response = self.client.post(
            reverse("core:submit_pledge", args=[self.bottle.bottle_id]),
            {
                "pledge_text": "I intend to attend the neighborhood meeting next month.",
                "impact_plan": "I will show up and write down one practical change.",
                "ai_consent": "on",
            },
        )

        self.assertEqual(response.status_code, 302)
        pledge = KarmaPledge.objects.get(user=self.author, bottle=self.bottle)
        self.assertEqual(pledge.status, "needs_trusted_review")
        self.assertIsNone(pledge.readiness_checked_at)
        self.assertEqual(pledge.readiness_feedback, "")
        self.assertRedirects(response, reverse("core:dashboard"))
        assess_readiness.assert_called_once()

    def test_trusted_review_permission_is_required_and_pass_advances_to_community(self):
        pledge = KarmaPledge.objects.create(
            submission_id="TEST-PLEDGE-TRUSTED-GATE",
            user=self.author,
            bottle=self.bottle,
            pledge_text="A pledge with a concrete and feasible action",
            impact_plan="A plan with a clear timeline and outcome",
            status="needs_trusted_review",
            readiness_feedback="Clear enough for trusted review.",
            readiness_checked_at=timezone.now(),
            readiness_concerns=["Confirm that the volunteer site has permission."],
        )
        url = reverse("core:validate_pledge", args=[pledge.pk])
        self.client.force_login(self.reviewers[0])

        self.assertEqual(self.client.get(url).status_code, 403)

        permission = Permission.objects.get(
            content_type__app_label="core",
            codename="review_trusted_pledge",
        )
        self.reviewers[0].user_permissions.add(permission)
        review_page = self.client.get(url)
        self.assertEqual(review_page.status_code, 200)
        self.assertContains(review_page, "Confirm that the volunteer site has permission.")
        response = self.client.post(
            url,
            {"approval": "true", "comments": "Good faith and feasible."},
        )

        self.assertEqual(response.status_code, 302)
        pledge.refresh_from_db()
        self.assertEqual(pledge.status, "needs_review")
        vote = PledgeVote.objects.get(pledge=pledge)
        self.assertEqual(vote.stage, "trusted_review")
        self.assertTrue(vote.approval)

        self.client.force_login(self.reviewers[1])
        response = self.client.post(
            url,
            {"approval": "true", "comments": "Community support"},
        )

        self.assertEqual(response.status_code, 302)
        pledge.refresh_from_db()
        self.assertEqual(pledge.status, "approved")
        self.assertFalse(pledge.rebate_processed)

    def test_community_approval_qualifies_and_extra_votes_only_add_support(self):
        pledge = KarmaPledge.objects.create(
            submission_id="TEST-PLEDGE-SUPPORT-COUNT",
            user=self.author,
            bottle=self.bottle,
            pledge_text="A pledge with a concrete and feasible action",
            impact_plan="A plan with a clear timeline and outcome",
            status="needs_review",
        )
        url = reverse("core:validate_pledge", args=[pledge.pk])

        self.client.force_login(self.reviewers[0])
        self.client.post(url, {"approval": "true", "comments": "Support"})
        pledge.refresh_from_db()
        self.assertEqual(pledge.status, "approved")
        self.assertFalse(pledge.rebate_processed)

        self.client.force_login(self.reviewers[1])
        response = self.client.post(url, {"approval": "true", "comments": "More support"})

        self.assertEqual(response.status_code, 302)
        pledge.refresh_from_db()
        self.assertEqual(pledge.status, "approved")
        self.assertEqual(pledge.approvals, 2)
        self.assertEqual(
            PledgeVote.objects.filter(
                pledge=pledge,
                stage="community",
                approval=True,
            ).count(),
            2,
        )
        self.assertFalse(pledge.rebate_processed)

    def test_each_account_can_validate_a_pledge_only_once(self):
        pledge = KarmaPledge.objects.create(
            submission_id="TEST-PLEDGE-DUPLICATE",
            user=self.author,
            bottle=self.bottle,
            pledge_text="A test pledge",
            impact_plan="A test plan",
            status="needs_review",
        )
        self.client.force_login(self.reviewers[0])
        url = reverse("core:validate_pledge", args=[pledge.pk])

        first = self.client.post(url, {"approval": "true", "comments": "Looks good"})
        second = self.client.post(url, {"approval": "true", "comments": "Second vote"})

        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 302)
        pledge.refresh_from_db()
        self.assertEqual(pledge.approvals, 1)
        self.assertEqual(len(pledge.validations), 1)
        self.assertFalse(pledge.rebate_processed)

    def test_community_approval_does_not_claim_that_a_rebate_was_paid(self):
        pledge = KarmaPledge.objects.create(
            submission_id="TEST-PLEDGE-APPROVAL",
            user=self.author,
            bottle=self.bottle,
            pledge_text="A test pledge",
            impact_plan="A test plan",
            status="needs_review",
        )
        url = reverse("core:validate_pledge", args=[pledge.pk])

        for reviewer in self.reviewers[:3]:
            self.client.force_login(reviewer)
            response = self.client.post(url, {"approval": "true", "comments": "Approved"})
            self.assertEqual(response.status_code, 302)

        pledge.refresh_from_db()
        self.assertEqual(pledge.approvals, 3)
        self.assertEqual(pledge.status, "approved")
        self.assertFalse(pledge.rebate_processed)
        self.assertEqual(len(pledge.validations), 3)

    def test_public_metrics_get_does_not_refresh_or_create_metrics(self):
        response = self.client.get(reverse("core:api_metrics"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["total_pledges"], 0)
        self.assertEqual(response.json()["last_updated"], None)
        self.assertEqual(MovementMetrics.objects.count(), 0)

    def test_dashboard_reflects_current_metrics_without_a_stored_snapshot(self):
        self.author.userprofile.country = "France"
        self.author.userprofile.save(update_fields=["country"])
        KarmaPledge.objects.create(
            submission_id="TEST-PLEDGE-METRICS",
            user=self.author,
            bottle=self.bottle,
            pledge_text="A test pledge",
            impact_plan="A test plan",
            status="approved",
            rebate_processed=True,
        )
        self.client.force_login(self.author)

        response = self.client.get(reverse("core:dashboard"))

        self.assertEqual(response.status_code, 200)
        metrics = response.context["metrics"]
        self.assertEqual(metrics["total_pledges"], 1)
        self.assertEqual(metrics["total_rebates"], 1)
        self.assertEqual(metrics["community_size"], 5)
        self.assertEqual(metrics["impact_stories"], 1)
        self.assertEqual(metrics["global_reach"], {"France": 1})
        self.assertEqual(MovementMetrics.objects.count(), 0)
        self.assertEqual(response.context["holiday_country"], "FR")
        self.assertContains(response, "Welcome to the Renais Movement")
        self.assertContains(response, 'id="holiday-region-select"')
        self.assertContains(response, "Pledge submitted")
        self.assertNotContains(
            response,
            reverse("core:submit_pledge", args=[self.bottle.bottle_id]),
        )

    def test_dashboard_displays_current_metrics_without_creating_a_record(self):
        self.client.force_login(self.author)
        response = self.client.get(reverse("core:dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["metrics"]["community_size"], 5)
        self.assertEqual(response.context["metrics"]["total_pledges"], 0)
        self.assertEqual(response.context["metrics"]["impact_stories"], 0)
        self.assertEqual(response.context["metrics"]["global_reach"], {})
        self.assertEqual(MovementMetrics.objects.count(), 0)
        self.assertContains(
            response,
            reverse("core:submit_pledge", args=[self.bottle.bottle_id]),
        )

    def test_dashboard_only_offers_unreviewed_community_pledges(self):
        eligible_author = User.objects.create_user(
            username="eligible-author",
            password="test-only-password",
        )
        eligible_bottle = Bottle.objects.create(
            bottle_id="TEST-BOTTLE-ELIGIBLE",
            batch_id="TEST-BATCH",
            production_date=date(2026, 1, 3),
            terroir_data={},
            registered=True,
            registered_to=eligible_author,
        )
        eligible = KarmaPledge.objects.create(
            submission_id="TEST-PLEDGE-ELIGIBLE",
            user=eligible_author,
            bottle=eligible_bottle,
            pledge_text="A pledge ready for community feedback",
            impact_plan="A plan ready for community feedback",
            status="needs_review",
        )

        reviewed_author = User.objects.create_user(
            username="reviewed-author",
            password="test-only-password",
        )
        reviewed_bottle = Bottle.objects.create(
            bottle_id="TEST-BOTTLE-REVIEWED",
            batch_id="TEST-BATCH",
            production_date=date(2026, 1, 4),
            terroir_data={},
            registered=True,
            registered_to=reviewed_author,
        )
        reviewed = KarmaPledge.objects.create(
            submission_id="TEST-PLEDGE-REVIEWED",
            user=reviewed_author,
            bottle=reviewed_bottle,
            pledge_text="A pledge already reviewed",
            impact_plan="A plan already reviewed",
            status="needs_review",
        )
        PledgeVote.objects.create(
            pledge=reviewed,
            voter=self.reviewers[0],
            approval=True,
        )

        own_bottle = Bottle.objects.create(
            bottle_id="TEST-BOTTLE-OWN-QUEUE",
            batch_id="TEST-BATCH",
            production_date=date(2026, 1, 6),
            terroir_data={},
            registered=True,
            registered_to=self.reviewers[0],
        )
        own_pledge = KarmaPledge.objects.create(
            submission_id="TEST-PLEDGE-OWN-QUEUE",
            user=self.reviewers[0],
            bottle=own_bottle,
            pledge_text="A pledge authored by the current reviewer",
            impact_plan="A plan authored by the current reviewer",
            status="needs_review",
        )
        closed_author = User.objects.create_user(
            username="closed-author",
            password="test-only-password",
        )
        closed_bottle = Bottle.objects.create(
            bottle_id="TEST-BOTTLE-CLOSED",
            batch_id="TEST-BATCH",
            production_date=date(2026, 1, 5),
            terroir_data={},
            registered=True,
            registered_to=closed_author,
        )
        KarmaPledge.objects.create(
            submission_id="TEST-PLEDGE-CLOSED",
            user=closed_author,
            bottle=closed_bottle,
            pledge_text="A pledge that is closed for review",
            impact_plan="A plan that is closed for review",
            status="approved",
        )

        self.client.force_login(self.reviewers[0])
        response = self.client.get(reverse("core:dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [pledge.pk for pledge in response.context["reviewable_pledges"]],
            [eligible.pk],
        )
        self.assertNotIn(own_pledge, response.context["reviewable_pledges"])
        self.assertContains(response, "Review pledge")
        self.assertContains(response, "Needs Review")
        self.assertNotContains(response, "Needs_Review")

    def test_authenticated_navigation_logs_out_with_post(self):
        login_response = self.client.post(
            reverse("login"),
            {
                "username": self.author.username,
                "password": "test-only-password",
            },
        )
        self.assertRedirects(login_response, reverse("core:dashboard"))

        response = self.client.get(reverse("core:dashboard"))

        self.assertContains(response, f'action="{reverse("logout")}"')
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)

        logout_response = self.client.post(reverse("logout"), follow=True)

        self.assertEqual(logout_response.status_code, 200)
        self.assertEqual(logout_response.redirect_chain[-1][0], reverse("login"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_public_metrics_endpoint_rejects_post(self):
        response = self.client.post(reverse("core:api_metrics"), {"refresh": True})

        self.assertEqual(response.status_code, 405)
        self.assertEqual(MovementMetrics.objects.count(), 0)

    def test_profile_is_created_for_new_users(self):
        user = User.objects.create_user(
            username="profile-user",
            password="test-only-password",
        )

        self.assertTrue(hasattr(user, "userprofile"))

    def test_empty_pledge_fields_are_rejected(self):
        self.client.force_login(self.author)
        response = self.client.post(
            reverse("core:submit_pledge", args=[self.bottle.bottle_id]),
            {"pledge_text": " ", "impact_plan": ""},
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(KarmaPledge.objects.exists())

    def test_short_pledge_fields_are_rejected_by_the_django_view(self):
        self.client.force_login(self.author)
        response = self.client.post(
            reverse("core:submit_pledge", args=[self.bottle.bottle_id]),
            {"pledge_text": "Too short", "impact_plan": "Also too short"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["form"].errors["pledge_text"][0],
            "Describe your pledge in at least 20 characters.",
        )
        self.assertEqual(
            response.context["form"].errors["impact_plan"][0],
            "Describe your impact plan in at least 20 characters.",
        )
        self.assertFalse(KarmaPledge.objects.exists())

    def test_pledge_form_enforces_server_side_character_limits(self):
        form = PledgeSubmissionForm(data={
            "pledge_text": "p" * 2001,
            "impact_plan": "i" * 20,
        })

        self.assertFalse(form.is_valid())
        self.assertIn("2,000 characters", form.errors["pledge_text"][0])

        form = PledgeSubmissionForm(data={
            "pledge_text": "p" * 20,
            "impact_plan": "i" * 4001,
        })

        self.assertFalse(form.is_valid())
        self.assertIn("4,000 characters", form.errors["impact_plan"][0])

    def test_malformed_vote_values_do_not_become_rejections(self):
        pledge = KarmaPledge.objects.create(
            submission_id="TEST-PLEDGE-INVALID-VOTE",
            user=self.author,
            bottle=self.bottle,
            pledge_text="A test pledge",
            impact_plan="A test plan",
            status="needs_review",
        )
        self.client.force_login(self.reviewers[0])
        url = reverse("core:validate_pledge", args=[pledge.pk])

        for payload in ({}, {"approval": "yes"}, {"approval": "TRUE"}):
            with self.subTest(payload=payload):
                response = self.client.post(url, payload)
                self.assertEqual(response.status_code, 302)
                self.assertFalse(
                    PledgeVote.objects.filter(pledge=pledge, voter=self.reviewers[0]).exists()
                )

        pledge.refresh_from_db()
        self.assertEqual(pledge.approvals, 0)
        self.assertEqual(pledge.status, "needs_review")
        self.assertEqual(pledge.validations, [])

    def test_same_user_cannot_submit_two_pledges_for_one_bottle(self):
        KarmaPledge.objects.create(
            submission_id="TEST-PLEDGE-ONE",
            user=self.author,
            bottle=self.bottle,
            pledge_text="A test pledge",
            impact_plan="A test plan",
            status="needs_review",
        )
        self.client.force_login(self.author)
        response = self.client.post(
            reverse("core:submit_pledge", args=[self.bottle.bottle_id]),
            {"pledge_text": "Another valid pledge", "impact_plan": "A second plan"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            KarmaPledge.objects.filter(user=self.author, bottle=self.bottle).count(),
            1,
        )

    def test_database_constraint_prevents_duplicate_votes(self):
        pledge = KarmaPledge.objects.create(
            submission_id="TEST-PLEDGE-CONSTRAINT",
            user=self.author,
            bottle=self.bottle,
            pledge_text="A test pledge",
            impact_plan="A test plan",
            status="needs_review",
        )
        PledgeVote.objects.create(
            pledge=pledge,
            voter=self.reviewers[0],
            approval=True,
        )

        with self.assertRaises(IntegrityError):
            PledgeVote.objects.create(
                pledge=pledge,
                voter=self.reviewers[0],
                approval=True,
            )

    def test_bottle_registration_requires_a_valid_unregistered_bottle(self):
        unregistered = Bottle.objects.create(
            bottle_id="TEST-BOTTLE-REGISTER",
            batch_id="TEST-BATCH",
            production_date=date(2026, 1, 2),
            terroir_data={"region": "test"},
            registered=False,
        )
        self.client.force_login(self.author)
        response = self.client.post(
            reverse("core:register_bottle"),
            {"bottle_id": unregistered.bottle_id},
        )

        self.assertEqual(response.status_code, 302)
        unregistered.refresh_from_db()
        self.assertTrue(unregistered.registered)
        self.assertEqual(unregistered.registered_to, self.author)

    def test_community_circle_can_be_created(self):
        self.client.force_login(self.author)
        response = self.client.post(
            reverse("core:circle_create"),
            {
                "name": "Test Circle",
                "location": "Test City",
                "description": "A test community.",
            },
        )

        circle = CommunityCircle.objects.get(name="Test Circle")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(circle.leader, self.author)
        self.assertTrue(circle.members.filter(id=self.author.id).exists())
        circle.members.add(self.reviewers[0])

        list_response = self.client.get(reverse("core:circle_list"))

        self.assertEqual(list_response.status_code, 200)
        self.assertEqual(list_response.context["circles"][0].member_count, 2)

    def test_story_curation_aggregates_recent_pledges_by_impact_type(self):
        KarmaPledge.objects.create(
            submission_id="TEST-STORY-ENV-RECENT",
            user=self.author,
            bottle=self.bottle,
            pledge_text="A recent environmental pledge",
            impact_plan="A recent environmental plan",
            impact_type="environmental",
        )
        community_bottle = Bottle.objects.create(
            bottle_id="TEST-BOTTLE-STORY-COMMUNITY",
            batch_id="TEST-BATCH",
            production_date=date(2026, 1, 6),
            terroir_data={},
        )
        KarmaPledge.objects.create(
            submission_id="TEST-STORY-COMMUNITY",
            user=self.author,
            bottle=community_bottle,
            pledge_text="A recent community pledge",
            impact_plan="A recent community plan",
            impact_type="community",
        )
        old_bottle = Bottle.objects.create(
            bottle_id="TEST-BOTTLE-STORY-OLD",
            batch_id="TEST-BATCH",
            production_date=date(2026, 1, 7),
            terroir_data={},
        )
        old_pledge = KarmaPledge.objects.create(
            submission_id="TEST-STORY-ENV-OLD",
            user=self.author,
            bottle=old_bottle,
            pledge_text="An old environmental pledge",
            impact_plan="An old environmental plan",
            impact_type="environmental",
        )
        KarmaPledge.objects.filter(pk=old_pledge.pk).update(
            timestamp=timezone.now() - timedelta(days=31)
        )

        self.assertEqual(
            StoryCurationService.generate_impact_report(),
            {"community": 1, "environmental": 1},
        )

    def test_pdf_upload_requires_pdf_magic_bytes(self):
        form = PDFUploadForm(
            data={"title": "Test", "description": "Test"},
            files={
                "pdf_file": SimpleUploadedFile(
                    "not-really.pdf",
                    b"not a pdf",
                    content_type="application/pdf",
                )
            },
        )

        self.assertFalse(form.is_valid())
        self.assertIn("valid PDF", form.errors["pdf_file"][0])

    def test_pdf_upload_paths_are_portable_and_discard_client_directories(self):
        user_path = user_pdf_upload_path(
            SimpleNamespace(user_id=42),
            r"..\..\private.pdf",
        )
        report_path = report_pdf_upload_path(
            SimpleNamespace(),
            "../../report.pdf",
        )

        self.assertEqual(user_path, "pdfs/user_uploads/42/private.pdf")
        self.assertTrue(report_path.startswith("pdfs/generated_reports/"))
        self.assertTrue(report_path.endswith("/report.pdf"))
        self.assertNotIn("\\", report_path)



class PDFReportEscapingTests(TestCase):
    def test_reportlab_content_is_escaped_as_plain_text(self):
        malicious_markup = '<img src="file:///private/path"><b>not formatting</b> & text'
        escaped = _escape_reportlab_text(malicious_markup)

        self.assertEqual(
            escaped,
            '&lt;img src="file:///private/path"&gt;&lt;b&gt;not formatting&lt;/b&gt; &amp; text',
        )
        self.assertNotIn("<img", escaped)
        self.assertNotIn("<b>", escaped)

    def test_non_string_report_values_are_safely_converted(self):
        self.assertEqual(_escape_reportlab_text(12345), "12345")


    def test_report_generation_rejects_get_without_creating_records(self):
        user = User.objects.create_user(
            username="report-get-user",
            password="test-only-password",
        )
        self.client.force_login(user)

        response = self.client.get(reverse("core:generate_report"))

        self.assertEqual(response.status_code, 405)
        self.assertEqual(GeneratedReport.objects.count(), 0)

    def test_general_report_returns_pdf_without_retaining_an_ownerless_copy(self):
        user = User.objects.create_user(
            username="general-report-user",
            password="test-only-password",
        )
        self.client.force_login(user)

        response = self.client.post(reverse("core:generate_report"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertEqual(
            response["Content-Disposition"],
            'attachment; filename="renais_impact_report.pdf"',
        )
        self.assertEqual(GeneratedReport.objects.count(), 0)


class SignupPasswordRenderingTests(TestCase):
    def test_invalid_signup_does_not_repopulate_password_input_values(self):
        submitted_password = "short"
        response = self.client.post(
            reverse("core:signup"),
            {
                "username": "signup-regression-user",
                "password1": submitted_password,
                "password2": submitted_password,
            },
        )

        self.assertEqual(response.status_code, 200)
        rendered = response.content.decode("utf-8")
        self.assertIn('name="password1"', rendered)
        self.assertIn('name="password2"', rendered)
        self.assertIn('type="password"', rendered)
        self.assertIn('class="form-control"', rendered)
        self.assertNotIn(f'value="{submitted_password}"', rendered)
        self.assertNotIn(f"value='{submitted_password}'", rendered)



class PersonalizationServiceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="personalization-user",
            password="test-only-password",
        )
        self.profile = self.user.userprofile

    def test_non_object_preferences_do_not_break_dashboard_recommendations(self):
        self.profile.preferences = ["not", "a", "mapping"]
        self.profile.save(update_fields=["preferences"])

        recommendations = PersonalizationService.generate_recommendations(self.user)

        self.assertEqual(recommendations, [])

    def test_invalid_scores_are_ignored_and_confidence_is_bounded(self):
        self.profile.preferences = {
            "preferred_causes": {
                "Community": 8,
                "Education": 6.5,
                "Above range": 12,
                "Negative": -1,
                "Boolean": True,
                "Text": "9",
                "Nested": {"score": 10},
                "Blank cause": " ",
            }
        }
        self.profile.save(update_fields=["preferences"])

        recommendations = PersonalizationService.generate_recommendations(self.user)

        self.assertEqual(
            [(item["value"], item["confidence"]) for item in recommendations],
            [("Above range", 1.0), ("Community", 0.8), ("Education", 0.65)],
        )
        self.assertTrue(all(0.0 <= item["confidence"] <= 1.0 for item in recommendations))


class AddTestBottlesCommandTests(TestCase):
    @skipUnless(connection.vendor == "sqlite", "Synthetic bottle seeding is SQLite-only.")
    @override_settings(DEBUG=True)
    def test_command_is_safe_deterministic_and_idempotent(self):
        output = StringIO()
        with TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                call_command("add_test_bottles", count=4, stdout=output)
                call_command("add_test_bottles", count=4, stdout=output)

        user = User.objects.get(username="test_user")
        bottles = Bottle.objects.filter(bottle_id__startswith="TEST_")
        self.assertEqual(bottles.count(), 4)
        self.assertFalse(user.has_usable_password())
        self.assertEqual(
            bottles.filter(registered=True, registered_to=user).count(),
            2,
        )
        self.assertEqual(
            bottles.filter(registered=False, registered_to__isnull=True).count(),
            2,
        )
        self.assertEqual(
            bottles.filter(registered=True, registered_to__isnull=True).count(),
            0,
        )
        self.assertIn("skipped 0 existing IDs", output.getvalue())
        self.assertIn("skipped 4 existing IDs", output.getvalue())

    def test_command_rejects_negative_counts_without_side_effects(self):
        with self.assertRaises(CommandError):
            call_command("add_test_bottles", count=-1)

        self.assertFalse(User.objects.filter(username="test_user").exists())
        self.assertFalse(Bottle.objects.exists())

    @skipUnless(connection.vendor == "sqlite", "Synthetic bottle seeding is SQLite-only.")
    @override_settings(DEBUG=True)
    def test_zero_count_does_not_create_a_test_account(self):
        call_command("add_test_bottles", count=0, stdout=StringIO())

        self.assertFalse(User.objects.filter(username="test_user").exists())
        self.assertFalse(Bottle.objects.exists())

    @skipUnless(connection.vendor == "sqlite", "Synthetic bottle seeding is SQLite-only.")
    @override_settings(DEBUG=True)
    def test_command_disables_legacy_plaintext_test_password(self):
        legacy_user = User.objects.create(
            username="test_user",
            email="test@renaisgin.com",
            password="testpassword123",
        )
        with TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                call_command("add_test_bottles", count=1, stdout=StringIO())

        legacy_user.refresh_from_db()
        self.assertFalse(legacy_user.has_usable_password())

    @skipUnless(connection.vendor != "sqlite", "This safety case requires a non-SQLite database.")
    @override_settings(DEBUG=True)
    def test_command_refuses_to_seed_on_non_sqlite_databases(self):
        with self.assertRaises(CommandError):
            call_command("add_test_bottles", count=1)

        self.assertFalse(User.objects.filter(username="test_user").exists())
        self.assertFalse(Bottle.objects.exists())

    @override_settings(DEBUG=False)
    def test_command_refuses_to_seed_when_debug_is_disabled(self):
        with self.assertRaises(CommandError):
            call_command("add_test_bottles", count=1)

        self.assertFalse(User.objects.filter(username="test_user").exists())
        self.assertFalse(Bottle.objects.exists())


class MetricsManagementCommandTests(TestCase):
    def test_metrics_commands_refresh_the_stored_snapshot(self):
        user = User.objects.create_user(
            username="metrics-command-user",
            password="test-only-password",
        )
        user.userprofile.country = "France"
        user.userprofile.save(update_fields=["country"])
        bottle = Bottle.objects.create(
            bottle_id="METRICS-COMMAND-BOTTLE",
            batch_id="METRICS-COMMAND-BATCH",
            production_date=date(2026, 1, 1),
            terroir_data={"region": "test"},
            registered=True,
            registered_to=user,
        )
        KarmaPledge.objects.create(
            submission_id="METRICS-COMMAND-PLEDGE",
            user=user,
            bottle=bottle,
            pledge_text="A metrics test pledge",
            impact_plan="A metrics test plan",
            status="approved",
            rebate_processed=True,
        )

        call_command("refresh_metrics", stdout=StringIO())
        call_command("initialize_ecosystem", stdout=StringIO())

        metrics = MovementMetrics.objects.get(pk=1)
        self.assertEqual(metrics.total_pledges, 1)
        self.assertEqual(metrics.total_rebates, 1)
        self.assertEqual(metrics.community_size, 1)
        self.assertEqual(metrics.impact_stories, 1)
        self.assertEqual(metrics.global_reach, {"France": 1})



class StoredFileDeletionTests(TestCase):
    def test_user_deletion_removes_cascaded_pdf_upload(self):
        with TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                user = User.objects.create_user(
                    username="file-owner",
                    password="test-only-password",
                )
                document = UserPDFDocument.objects.create(
                    user=user,
                    title="Private upload",
                    pdf_file=SimpleUploadedFile(
                        "private.pdf",
                        b"%PDF-1.4 test document",
                        content_type="application/pdf",
                    ),
                )
                stored_name = document.pdf_file.name
                storage = document.pdf_file.storage
                self.assertTrue(storage.exists(stored_name))

                with self.captureOnCommitCallbacks(execute=True):
                    user.delete()

                self.assertFalse(storage.exists(stored_name))
                self.assertFalse(UserPDFDocument.objects.filter(pk=document.pk).exists())

    def test_bottle_deletion_removes_its_generated_qr_code(self):
        with TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                bottle = Bottle.objects.create(
                    bottle_id="FILE-CLEANUP-BOTTLE",
                    batch_id="FILE-CLEANUP-BATCH",
                    production_date=date(2026, 1, 1),
                    terroir_data={"region": "test"},
                )
                stored_name = bottle.qr_code.name
                storage = bottle.qr_code.storage
                self.assertTrue(storage.exists(stored_name))

                with self.captureOnCommitCallbacks(execute=True):
                    bottle.delete()

                self.assertFalse(storage.exists(stored_name))

    def test_generated_report_deletion_removes_its_pdf(self):
        with TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                report = GeneratedReport.objects.create(
                    report_type="impact",
                    title="File cleanup test",
                    pdf_file=SimpleUploadedFile(
                        "report.pdf",
                        b"%PDF-1.4 test report",
                        content_type="application/pdf",
                    ),
                )
                stored_name = report.pdf_file.name
                storage = report.pdf_file.storage
                self.assertTrue(storage.exists(stored_name))

                with self.captureOnCommitCallbacks(execute=True):
                    report.delete()

                self.assertFalse(storage.exists(stored_name))


    @patch("core.signals.transaction.on_commit")
    def test_bottle_file_cleanup_is_deferred_until_commit_callback(self, on_commit):
        with TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                bottle = Bottle.objects.create(
                    bottle_id="FILE-DEFERRED-CLEANUP",
                    batch_id="FILE-DEFERRED-BATCH",
                    production_date=date(2026, 1, 1),
                    terroir_data={"region": "test"},
                )
                stored_name = bottle.qr_code.name
                storage = bottle.qr_code.storage
                self.assertTrue(storage.exists(stored_name))

                bottle.delete()

                self.assertTrue(storage.exists(stored_name))
                on_commit.assert_called_once()
                callback = on_commit.call_args.args[0]
                callback()
                self.assertFalse(storage.exists(stored_name))


class StoredFileRollbackTests(TransactionTestCase):
    def test_rolled_back_bottle_deletion_preserves_qr_code_file(self):
        with TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                bottle = Bottle.objects.create(
                    bottle_id="FILE-ROLLBACK-BOTTLE",
                    batch_id="FILE-ROLLBACK-BATCH",
                    production_date=date(2026, 1, 1),
                    terroir_data={"region": "test"},
                )
                stored_name = bottle.qr_code.name
                storage = bottle.qr_code.storage
                bottle_pk = bottle.pk
                self.assertTrue(storage.exists(stored_name))

                with self.assertRaises(RuntimeError):
                    with transaction.atomic():
                        bottle.delete()
                        raise RuntimeError("force rollback")

                self.assertTrue(Bottle.objects.filter(pk=bottle_pk).exists())
                self.assertTrue(storage.exists(stored_name))
