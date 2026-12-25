from django.db.models import F

from subscription_app.models import (
    CompanySubscriptionUsage,
    Subscription,
    SubscriptionRenewal,
)


class SubscriptionRenewalRepository:

    @staticmethod
    def get_for_payment(payment_id, for_update=False):
        renewals = SubscriptionRenewal.objects.filter(
            payment_id=payment_id,
        )
        if for_update:
            renewals = renewals.select_for_update()
        return renewals.first()

    @staticmethod
    def get_pending_for_subscription(subscription_id, for_update=False):
        renewals = (
            SubscriptionRenewal.objects
            .select_related("payment")
            .filter(
                subscription_id=subscription_id,
                payment__status="PENDING",
            )
            .order_by("-created_at", "-id")
        )
        if for_update:
            renewals = renewals.select_for_update()
        return renewals

    @staticmethod
    def get_due_period_rollover_subscription_ids(current_time):
        return list(
            Subscription.objects.filter(
                status=Subscription.SubscriptionStatus.ACTIVE,
                end_date__gt=current_time,
                usage_records__period_end__lte=current_time,
                usage_records__period_end__lt=F("end_date"),
            )
            .order_by("pk")
            .values_list("pk", flat=True)
            .distinct()
        )

    @staticmethod
    def get_latest_usage_period_for_update(subscription_id):
        return (
            CompanySubscriptionUsage.objects
            .select_for_update()
            .filter(subscription_id=subscription_id)
            .order_by("-period_start", "-id")
            .first()
        )

    @staticmethod
    def get_current_usage_period(subscription_id, current_time):
        return (
            CompanySubscriptionUsage.objects
            .filter(
                subscription_id=subscription_id,
                period_start__lte=current_time,
                period_end__gt=current_time,
            )
            .order_by("-period_start", "-id")
            .first()
        )
