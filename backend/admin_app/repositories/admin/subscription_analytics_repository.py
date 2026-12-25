from django.db.models import (
    Case,
    CharField,
    Count,
    DateTimeField,
    Q,
    Sum,
    Value,
    When,
)
from django.db.models.functions import Coalesce, NullIf, TruncMonth, TruncYear
from django.utils import timezone

from subscription_app.models import Payment, Subscription, SubscriptionPlan


class AdminSubscriptionAnalyticsRepository:
    @staticmethod
    def get_analytics(
        start_at,
        end_before,
        granularity,
        status_filter="",
        plan_filter="",
    ):
        subscription_plan_name = Coalesce(
            NullIf("plan_name", Value("")),
            "plan__name",
            output_field=CharField(),
        )
        subscriptions = (
            Subscription.objects
            .annotate(analytics_plan_name=subscription_plan_name)
            .filter(
                created_at__gte=start_at,
                created_at__lt=end_before,
            )
        )
        if status_filter:
            subscriptions = subscriptions.filter(status=status_filter)
        if plan_filter:
            subscriptions = subscriptions.filter(
                analytics_plan_name=plan_filter,
            )

        subscription_summary = subscriptions.aggregate(
            total_subscriptions=Count("pk"),
            active_subscriptions=Count(
                "pk",
                filter=Q(status=Subscription.SubscriptionStatus.ACTIVE),
            ),
            expired_subscriptions=Count(
                "pk",
                filter=Q(status=Subscription.SubscriptionStatus.EXPIRED),
            ),
        )
        subscription_status_counts = (
            subscriptions.values("status")
            .annotate(count=Count("pk"))
            .order_by("status")
        )
        subscription_plan_counts = (
            subscriptions.values("analytics_plan_name")
            .annotate(count=Count("pk"))
            .order_by("analytics_plan_name")
        )

        truncate_period = (
            TruncMonth if granularity == "MONTHLY" else TruncYear
        )
        current_timezone = timezone.get_current_timezone()
        subscription_growth = (
            subscriptions
            .annotate(
                period=truncate_period(
                    "created_at",
                    tzinfo=current_timezone,
                ),
            )
            .values("period")
            .annotate(count=Count("pk"))
            .order_by("period")
        )

        fallback_payment_plan_name = Coalesce(
            NullIf("subscription_plan_name_snapshot", Value("")),
            NullIf("subscription__plan_name", Value("")),
            "subscription__plan__name",
            output_field=CharField(),
        )
        upgrade_plan_name = Coalesce(
            NullIf("subscription_upgrade__target_plan_name", Value("")),
            fallback_payment_plan_name,
            output_field=CharField(),
        )
        downgrade_plan_name = Coalesce(
            NullIf("subscription_downgrade__target_plan_name", Value("")),
            fallback_payment_plan_name,
            output_field=CharField(),
        )
        payment_plan_name = Case(
            When(
                payment_type=Payment.PaymentType.SUBSCRIPTION_UPGRADE,
                then=upgrade_plan_name,
            ),
            When(
                payment_type=Payment.PaymentType.SUBSCRIPTION_DOWNGRADE,
                then=downgrade_plan_name,
            ),
            default=fallback_payment_plan_name,
            output_field=CharField(),
        )
        payment_subscription_status = Coalesce(
            "subscription__status",
            "subscription_renewal__subscription__status",
            "subscription_upgrade__subscription__status",
            "subscription_downgrade__subscription__status",
            output_field=CharField(),
        )
        payments = (
            Payment.objects
            .filter(
                status=Payment.PaymentStatus.SUCCESS,
                payment_type__in=(
                    Payment.PaymentType.SUBSCRIPTION,
                    Payment.PaymentType.SUBSCRIPTION_UPGRADE,
                    Payment.PaymentType.SUBSCRIPTION_DOWNGRADE,
                ),
            )
            .annotate(
                analytics_payment_date=Coalesce(
                    "paid_at",
                    "created_at",
                    output_field=DateTimeField(),
                ),
                analytics_plan_name=payment_plan_name,
                analytics_subscription_status=payment_subscription_status,
            )
            .filter(
                analytics_payment_date__gte=start_at,
                analytics_payment_date__lt=end_before,
            )
        )
        if status_filter:
            payments = payments.filter(
                analytics_subscription_status=status_filter,
            )
        if plan_filter:
            payments = payments.filter(
                analytics_plan_name=plan_filter,
            )

        revenue_totals = (
            payments.values("currency")
            .annotate(amount=Sum("amount"))
            .order_by("currency")
        )
        revenue_trend = (
            payments
            .annotate(
                period=truncate_period(
                    "analytics_payment_date",
                    tzinfo=current_timezone,
                ),
            )
            .values("period", "currency")
            .annotate(amount=Sum("amount"))
            .order_by("period", "currency")
        )
        plan_options = (
            SubscriptionPlan.objects
            .values_list("name", flat=True)
            .distinct()
            .order_by("name")
        )

        return {
            "subscription_summary": subscription_summary,
            "subscription_status_counts": subscription_status_counts,
            "subscription_plan_counts": subscription_plan_counts,
            "subscription_growth": subscription_growth,
            "revenue_totals": revenue_totals,
            "revenue_trend": revenue_trend,
            "plan_options": plan_options,
        }
