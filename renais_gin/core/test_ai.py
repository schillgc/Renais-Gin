import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .ai import (
    AIServiceError,
    assess_pledge_readiness,
    generate_pledge_coaching,
)
from .models import AIUsageDailyQuota, AIUsageRecord


User = get_user_model()


class PledgeCoachEndpointTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="coach-user",
            password="test-only-password",
        )
        self.client.force_login(self.user)
        self.url = reverse("core:ai_pledge_coach")
        self.payload = {
            "pledge_text": "I will volunteer at the local garden.",
            "impact_plan": "I will help for two hours each month.",
            "consent": True,
        }

    def post_json(self, payload=None):
        return self.client.post(
            self.url,
            data=json.dumps(self.payload if payload is None else payload),
            content_type="application/json",
        )

    @override_settings(AI_ENABLED=False)
    def test_disabled_provider_is_not_called(self):
        response = self.post_json()

        self.assertEqual(response.status_code, 503)
        self.assertEqual(AIUsageRecord.objects.count(), 0)

    def test_authentication_is_required(self):
        self.client.logout()

        response = self.post_json()

        self.assertEqual(response.status_code, 302)
        self.assertEqual(AIUsageRecord.objects.count(), 0)

    @override_settings(AI_ENABLED=True, AI_PROVIDER="ollama")
    @patch("core.views.generate_pledge_coaching")
    def test_consent_is_required_before_any_provider_request(self, generate):
        response = self.post_json({**self.payload, "consent": False})

        self.assertEqual(response.status_code, 400)
        generate.assert_not_called()
        self.assertEqual(AIUsageRecord.objects.count(), 0)

    @override_settings(AI_ENABLED=True, AI_PROVIDER="ollama")
    @patch(
        "core.views.generate_pledge_coaching",
        return_value="<script>not HTML</script>",
    )
    def test_feedback_is_returned_without_storing_prompt_or_output(
        self,
        generate,
    ):
        response = self.post_json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"feedback": "<script>not HTML</script>"})
        generate.assert_called_once_with(
            self.payload["pledge_text"],
            self.payload["impact_plan"],
        )
        record = AIUsageRecord.objects.get()
        self.assertEqual(record.user, self.user)
        self.assertEqual(record.provider, "ollama")
        self.assertEqual(record.feature, "pledge_coach")
        self.assertEqual(
            {field.name for field in AIUsageRecord._meta.fields},
            {"id", "user", "provider", "feature", "requested_at"},
        )

    @override_settings(
        AI_ENABLED=True,
        AI_PROVIDER="ollama",
        AI_REQUEST_LIMIT_PER_USER_HOUR=1,
        AI_REQUEST_LIMIT_PER_PROVIDER_DAY=1,
    )
    @patch("core.views.generate_pledge_coaching", return_value="Try adding a date.")
    def test_request_limits_apply_before_provider_calls(self, generate):
        first = self.post_json()
        second = self.post_json()

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 429)
        self.assertEqual(generate.call_count, 1)
        self.assertEqual(AIUsageRecord.objects.count(), 1)

    @override_settings(
        AI_ENABLED=True,
        AI_PROVIDER="ollama",
        AI_REQUEST_LIMIT_PER_USER_HOUR=5,
        AI_REQUEST_LIMIT_PER_PROVIDER_DAY=1,
    )
    @patch("core.views.generate_pledge_coaching", return_value="Try adding a date.")
    def test_daily_provider_limit_is_shared_across_accounts(self, generate):
        first = self.post_json()
        another_user = User.objects.create_user(
            username="another-coach-user",
            password="test-only-password",
        )
        self.client.force_login(another_user)
        second = self.post_json()

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 429)
        generate.assert_called_once()
        self.assertEqual(AIUsageDailyQuota.objects.get().request_count, 1)

    @override_settings(AI_ENABLED=True, AI_PROVIDER="ollama")
    @patch(
        "core.views.generate_pledge_coaching",
        side_effect=AIServiceError("provider detail must not be exposed"),
    )
    def test_provider_failure_is_generic_and_request_metadata_remains_rate_limited(
        self,
        generate,
    ):
        response = self.post_json()

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json(),
            {"error": "AI feedback is temporarily unavailable."},
        )
        self.assertEqual(AIUsageRecord.objects.count(), 1)
        self.assertNotIn("provider detail", response.content.decode())

    @override_settings(AI_ENABLED=True, AI_PROVIDER="ollama")
    def test_request_body_is_bounded(self):
        response = self.post_json({"pledge_text": "x" * 9000, "consent": True})

        self.assertEqual(response.status_code, 413)
        self.assertEqual(AIUsageRecord.objects.count(), 0)

    @override_settings(AI_ENABLED=True, AI_PROVIDER="ollama")
    def test_csrf_is_required(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        response = client.post(
            self.url,
            data=json.dumps(self.payload),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(AIUsageRecord.objects.count(), 0)


class AIProviderTests(TestCase):
    @override_settings(
        AI_PROVIDER="ollama",
        AI_OLLAMA_BASE_URL="http://127.0.0.1:11434",
        AI_OLLAMA_MODEL="gemma3:4b",
    )
    @patch(
        "core.ai._post_json",
        return_value={
            "message": {
                "content": json.dumps({
                    "ready": True,
                    "concerns": ["Confirm permission with the garden organizer."],
                    "feedback": "Clear enough for trusted review.",
                })
            }
        },
    )
    def test_readiness_review_returns_validated_risk_flags(self, post_json):
        result = assess_pledge_readiness("A pledge", "A plan")

        self.assertTrue(result["ready"])
        self.assertEqual(
            result["concerns"],
            ["Confirm permission with the garden organizer."],
        )
        self.assertEqual(result["feedback"], "Clear enough for trusted review.")
        args, _ = post_json.call_args
        self.assertEqual(args[1]["format"], "json")
        self.assertFalse(args[1]["think"])
        self.assertIn("potentially unlawful activity", args[1]["messages"][0]["content"])
        self.assertIn("not an official Renais Gin policy", args[1]["messages"][0]["content"])

    @override_settings(AI_PROVIDER="ollama")
    @patch(
        "core.ai._post_json",
        return_value={
            "message": {
                "content": '{"ready":"yes","concerns":[],"feedback":"Not valid"}'
            }
        },
    )
    def test_readiness_review_rejects_malformed_decision(self, post_json):
        with self.assertRaises(AIServiceError):
            assess_pledge_readiness("A pledge", "A plan")

    @override_settings(
        AI_PROVIDER="ollama",
        AI_OLLAMA_BASE_URL="http://127.0.0.1:11434",
        AI_OLLAMA_MODEL="gemma3:4b",
    )
    @patch(
        "core.ai._post_json",
        return_value={"message": {"content": "Add a clear timeline."}},
    )
    def test_ollama_provider_uses_non_streaming_bounded_chat(self, post_json):
        feedback = generate_pledge_coaching("A pledge", "A plan")

        self.assertEqual(feedback, "Add a clear timeline.")
        args, _ = post_json.call_args
        self.assertEqual(args[0], "http://127.0.0.1:11434/api/chat")
        self.assertEqual(args[1]["model"], "gemma3:4b")
        self.assertFalse(args[1]["stream"])
        self.assertEqual(args[1]["options"]["num_predict"], 250)
        self.assertIn("A pledge", args[1]["messages"][1]["content"])

    @override_settings(
        AI_PROVIDER="cloudflare",
        AI_CLOUDFLARE_ACCOUNT_ID="a" * 32,
        AI_CLOUDFLARE_API_TOKEN="test-token",
    )
    @patch(
        "core.ai._post_json",
        return_value={"success": True, "result": {"response": "Add a clear timeline."}},
    )
    def test_cloudflare_provider_uses_configured_credentials_and_bounded_output(
        self,
        post_json,
    ):
        feedback = generate_pledge_coaching("A pledge", "A plan")

        self.assertEqual(feedback, "Add a clear timeline.")
        args, kwargs = post_json.call_args
        self.assertIn("accounts/" + "a" * 32 + "/ai/run/", args[0])
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer test-token")
        self.assertEqual(args[1]["max_tokens"], 250)

    @override_settings(
        AI_PROVIDER="cloudflare",
        AI_CLOUDFLARE_ACCOUNT_ID="a" * 32,
        AI_CLOUDFLARE_API_TOKEN="test-token",
    )
    @patch("core.ai._post_json", return_value={"success": False})
    def test_invalid_provider_response_raises_safe_service_error(self, post_json):
        with self.assertRaises(AIServiceError):
            generate_pledge_coaching("A pledge", "A plan")

    @override_settings(
        AI_PROVIDER="cloudflare",
        AI_CLOUDFLARE_ACCOUNT_ID="a" * 32,
        AI_CLOUDFLARE_API_TOKEN="test-token",
    )
    @patch(
        "core.ai._post_json",
        return_value={"success": True, "result": {"response": "x" * 2500}},
    )
    def test_feedback_length_is_bounded(self, post_json):
        feedback = generate_pledge_coaching("A pledge", "A plan")

        self.assertEqual(len(feedback), 2000)
