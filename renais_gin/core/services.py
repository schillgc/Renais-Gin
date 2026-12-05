import math
from datetime import timedelta

import holidays
from django.contrib.auth.models import User
from django.db.models import Count, Q
from django.utils import timezone

from .models import KarmaPledge, MovementMetrics, UserProfile


class HolidayCalendarService:
    """Provide nearby public holidays without external API or AI requests."""

    SOUTHERN_HEMISPHERE = frozenset({
        "AR", "AU", "BO", "BR", "BW", "CL", "FJ", "LS", "MG", "MZ",
        "NA", "NZ", "PE", "PG", "PY", "SB", "SZ", "TO", "UY", "VU",
        "WS", "ZA",
    })

    @staticmethod
    def supported_regions():
        return tuple(sorted(
            country_code
            for country_code in holidays.list_supported_countries()
            if len(country_code) == 2 and country_code.isalpha()
        ))

    @classmethod
    def country_code_for(cls, country):
        if not isinstance(country, str) or not country.strip():
            return ""

        country = country.strip()
        if country.upper() in cls.supported_regions():
            return country.upper()

        try:
            calendar = holidays.country_holidays(
                country,
                years=[timezone.localdate().year],
            )
        except NotImplementedError:
            return ""
        return getattr(calendar, "country", "").upper()

    @classmethod
    def upcoming_holidays(cls, country_code, start_date, days=60, limit=3):
        if country_code not in cls.supported_regions():
            raise ValueError("Unsupported holiday region.")

        end_date = start_date + timedelta(days=days)
        years = range(start_date.year, end_date.year + 1)
        calendar = holidays.country_holidays(
            country_code,
            years=years,
            observed=True,
        )

        return [
            {
                "date": holiday_date.isoformat(),
                "name": name,
                "season": cls._season_for(country_code, holiday_date, name),
            }
            for holiday_date, name in sorted(calendar.items())
            if start_date <= holiday_date <= end_date
        ][:limit]

    @classmethod
    def _season_for(cls, country_code, holiday_date, holiday_name):
        if "new year" in holiday_name.lower():
            return "new-year"

        if holiday_date.month in (12, 1, 2):
            season = "winter"
        elif holiday_date.month in (3, 4, 5):
            season = "spring"
        elif holiday_date.month in (6, 7, 8):
            season = "summer"
        else:
            season = "autumn"

        if country_code in cls.SOUTHERN_HEMISPHERE:
            return {
                "winter": "summer",
                "spring": "autumn",
                "summer": "winter",
                "autumn": "spring",
            }[season]
        return season


class PledgeClassificationService:
    """Classify a pledge's stated focus without judging its validity."""

    @staticmethod
    def classify_impact_type(impact_plan):
        """Classify the stated impact focus for display."""
        plan_lower = impact_plan.lower()
        if any(word in plan_lower for word in ['environment', 'sustainable', 'recycle', 'planet']):
            return 'environmental'
        elif any(word in plan_lower for word in ['community', 'local', 'neighborhood', 'help']):
            return 'community'
        elif any(word in plan_lower for word in ['education', 'teach', 'learn', 'school']):
            return 'education'
        else:
            return 'other'


class StoryCurationService:
    """Service for curating and analyzing community stories"""

    @staticmethod
    def generate_impact_report(timeframe_days=30):
        """Generate impact report from stories"""
        time_threshold = timezone.now() - timedelta(days=timeframe_days)
        return dict(
            KarmaPledge.objects.filter(timestamp__gte=time_threshold)
            .values("impact_type")
            .annotate(count=Count("pk"))
            .values_list("impact_type", "count")
        )


class CommunityGrowthService:
    """Service for managing community growth and engagement"""

    @staticmethod
    def identify_potential_leaders(min_engagement=10.0):
        """Identify community members with leadership potential"""
        potential_leaders = User.objects.annotate(
            pledge_count=Count('karmapledge')
        ).filter(pledge_count__gte=min_engagement).exclude(
            led_circles__isnull=False
        )

        return [(user, user.pledge_count) for user in potential_leaders]


class PersonalizationService:
    """Service for personalized user experiences"""

    @staticmethod
    def generate_recommendations(user):
        """Generate personalized recommendations for user"""
        profile = getattr(user, 'userprofile', None)
        if profile is None:
            return []

        recommendations = []

        # Recommend causes based on preferences
        preferences = profile.preferences
        if not isinstance(preferences, dict):
            return recommendations

        preferred_causes = preferences.get('preferred_causes', {})
        if isinstance(preferred_causes, dict):
            valid_causes = []
            for cause, score in preferred_causes.items():
                if (
                    not isinstance(cause, str)
                    or not cause.strip()
                    or isinstance(score, bool)
                    or not isinstance(score, (int, float))
                ):
                    continue
                try:
                    numeric_score = float(score)
                except (OverflowError, TypeError, ValueError):
                    continue
                if not math.isfinite(numeric_score) or numeric_score < 0:
                    continue
                valid_causes.append((cause.strip(), min(numeric_score, 10.0)))

            top_causes = sorted(
                valid_causes, key=lambda item: item[1], reverse=True
            )[:3]
            for cause, score in top_causes:
                recommendations.append({
                    'type': 'cause',
                    'value': cause,
                    'confidence': score / 10.0,
                })

        return recommendations


class MovementMetricsService:
    """Service for tracking and updating movement metrics"""

    @staticmethod
    def get_current_metrics():
        """Calculate current aggregate values without writing a snapshot."""
        pledge_counts = KarmaPledge.objects.aggregate(
            total_pledges=Count("pk"),
            total_rebates=Count("pk", filter=Q(rebate_processed=True)),
            impact_stories=Count("pk", filter=Q(status="approved")),
        )
        global_reach = {
            entry["country"]: entry["count"]
            for entry in UserProfile.objects.exclude(country="").values("country").annotate(
                count=Count("pk")
            )
        }

        return {
            **pledge_counts,
            "community_size": UserProfile.objects.count(),
            "global_reach": global_reach,
        }

    @staticmethod
    def update_metrics():
        """Persist a snapshot of current movement metrics."""
        metrics, _ = MovementMetrics.objects.get_or_create(pk=1)
        current_metrics = MovementMetricsService.get_current_metrics()
        metrics.total_pledges = current_metrics["total_pledges"]
        metrics.total_rebates = current_metrics["total_rebates"]
        metrics.community_size = current_metrics["community_size"]
        metrics.impact_stories = current_metrics["impact_stories"]
        metrics.global_reach = current_metrics["global_reach"]
        metrics.save()

        return metrics
