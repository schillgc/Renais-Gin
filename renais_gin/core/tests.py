from datetime import date, timedelta
from io import StringIO
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .forms import PDFUploadForm, PledgeSubmissionForm
from .models import (
    Bottle,
    CommunityCircle,
    GeneratedReport,
    KarmaPledge,
    MovementMetrics,
    PledgeVote,
    report_pdf_upload_path,
    user_pdf_upload_path,
)
from .views import _escape_reportlab_text
from .services import PersonalizationService, StoryCurationService


User = get_user_model()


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

    def test_valid_pledges_always_reach_community_review(self):
        self.client.force_login(self.author)
        response = self.client.post(
            reverse("core:submit_pledge", args=[self.bottle.bottle_id]),
            {
                "pledge_text": "I intend to attend the neighborhood meeting next month.",
                "impact_plan": "I will show up and write down one practical change.",
            },
        )

        self.assertEqual(response.status_code, 302)
        pledge = KarmaPledge.objects.get(user=self.author, bottle=self.bottle)
        self.assertEqual(pledge.status, "needs_review")
        self.assertEqual(pledge.approvals, 0)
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

    @override_settings(DEBUG=True)
    def test_zero_count_does_not_create_a_test_account(self):
        call_command("add_test_bottles", count=0, stdout=StringIO())

        self.assertFalse(User.objects.filter(username="test_user").exists())
        self.assertFalse(Bottle.objects.exists())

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
