from datetime import datetime, time, timedelta
from decimal import Decimal

from django.utils import timezone

from admin_app.repositories.admin.subscription_analytics_repository import (
    AdminSubscriptionAnalyticsRepository,
)
from subscription_app.models import Subscription


class AdminSubscriptionAnalyticsService:
    @staticmethod
    def _period_label(period, granularity):
        if granularity == "YEARLY":
            return period.strftime("%Y")
        return period.strftime("%Y-%m")

    @staticmethod
    def _percentage(count, total):
        if not total:
            return Decimal("0.00")
        return (
            Decimal(count) * Decimal("100") / Decimal(total)
        ).quantize(Decimal("0.01"))

    @staticmethod
    def get_analytics(
        start_date,
        end_date,
        granularity="MONTHLY",
        status="",
        plan="",
    ):
        current_timezone = timezone.get_current_timezone()
        start_at = timezone.make_aware(
            datetime.combine(start_date, time.min),
            current_timezone,
        )
        end_before = timezone.make_aware(
            datetime.combine(end_date + timedelta(days=1), time.min),
            current_timezone,
        )
        analytics = AdminSubscriptionAnalyticsRepository.get_analytics(
            start_at=start_at,
            end_before=end_before,
            granularity=granularity,
            status_filter=status,
            plan_filter=plan,
        )

        subscription_summary = analytics["subscription_summary"]
        total_subscriptions = subscription_summary["total_subscriptions"]
        status_counts = {
            row["status"]: row["count"]
            for row in analytics["subscription_status_counts"]
        }
        status_distribution = [
            {
                "status": value,
                "count": status_counts.get(value, 0),
                "percentage": AdminSubscriptionAnalyticsService._percentage(
                    status_counts.get(value, 0),
                    total_subscriptions,
                ),
            }
            for value, _label in Subscription.SubscriptionStatus.choices
        ]

        plan_counts = list(analytics["subscription_plan_counts"])
        plan_total = sum(row["count"] for row in plan_counts)
        plan_distribution = [
            {
                "plan": row["analytics_plan_name"],
                "count": row["count"],
                "percentage": AdminSubscriptionAnalyticsService._percentage(
                    row["count"],
                    plan_total,
                ),
            }
            for row in plan_counts
            if row["analytics_plan_name"]
        ]

        return {
            "filters": {
                "start_date": start_date,
                "end_date": end_date,
                "granularity": granularity,
                "status": status,
                "plan": plan,
            },
            "summary": {
                **subscription_summary,
                "total_revenue": [
                    {"currency": row["currency"], "amount": row["amount"]}
                    for row in analytics["revenue_totals"]
                    if row["currency"] and row["amount"] is not None
                ],
            },
            "subscription_growth": [
                {
                    "period": AdminSubscriptionAnalyticsService._period_label(
                        row["period"],
                        granularity,
                    ),
                    "count": row["count"],
                }
                for row in analytics["subscription_growth"]
            ],
            "status_distribution": status_distribution,
            "revenue_trend": [
                {
                    "period": AdminSubscriptionAnalyticsService._period_label(
                        row["period"],
                        granularity,
                    ),
                    "currency": row["currency"],
                    "amount": row["amount"],
                }
                for row in analytics["revenue_trend"]
                if row["currency"] and row["amount"] is not None
            ],
            "plan_distribution": plan_distribution,
            "filter_options": {
                "statuses": [
                    {"value": value, "label": label}
                    for value, label in Subscription.SubscriptionStatus.choices
                ],
                "plans": [
                    {"value": name, "label": name.title()}
                    for name in analytics["plan_options"]
                ],
            },
        }
