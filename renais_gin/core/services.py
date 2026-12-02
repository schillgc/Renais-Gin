from collections import defaultdict
from datetime import timedelta
import math

from django.contrib.auth.models import User
from django.db.models import Count, Q
from django.utils import timezone

from .models import KarmaPledge, MovementMetrics, UserProfile


class KarmaValidationService:
    """Service for validating community pledges"""

    @staticmethod
    def analyze_pledge_sentiment(pledge_text):
        """Analyze the authenticity and sentiment of a pledge"""
        positive_words = ['plant', 'help', 'support', 'create', 'improve', 'better', 'community', 'green',
                          'sustainable']
        pledge_lower = pledge_text.lower()

        # Count positive words
        positive_count = sum(1 for word in positive_words if word in pledge_lower)

        # Simple score based on positive words and length
        word_count = len(pledge_text.split())
        if word_count == 0:
            return 0.0

        score = min(positive_count / 5.0, 1.0) * 0.7 + min(word_count / 50.0, 1.0) * 0.3
        return score

    @staticmethod
    def validate_submission(pledge_text, impact_plan):
        """Validate a community submission"""
        sentiment_score = KarmaValidationService.analyze_pledge_sentiment(pledge_text)

        if sentiment_score < 0.3:
            return {"status": "rejected", "reason": "Pledge lacks authenticity"}
        return {"status": "needs_review", "score": sentiment_score}

    @staticmethod
    def classify_impact_type(impact_plan):
        """Classify impact type from text"""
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
        recent_pledges = KarmaPledge.objects.filter(timestamp__gte=time_threshold)

        impact_categories = defaultdict(int)
        for pledge in recent_pledges:
            impact_categories[pledge.impact_type] += 1

        return dict(impact_categories)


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
