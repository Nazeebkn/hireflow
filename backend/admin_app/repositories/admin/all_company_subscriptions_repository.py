from django.db.models import Count, Q, Sum

from subscription_app.models import Payment, Subscription


class AdminAllCompanySubscriptionsRepository:
    @staticmethod
    def get_subscription_for_status_action(subscription_id):
        return (
            Subscription.objects
            .select_related("company__user")
            .filter(pk=subscription_id)
            .first()
        )

    @staticmethod
    def get_subscriptions_and_summary(page=1, page_size=20):
        queryset = (
            Subscription.objects
            .select_related("company", "plan")
            .order_by("-created_at", "-pk")
        )
        counts = queryset.aggregate(
            total_count=Count("pk"),
            active_count=Count(
                "pk",
                filter=Q(status=Subscription.SubscriptionStatus.ACTIVE),
            ),
            expired_count=Count(
                "pk",
                filter=Q(status=Subscription.SubscriptionStatus.EXPIRED),
            ),
        )
        offset = (page - 1) * page_size
        subscriptions = queryset[offset:offset + page_size]

        revenue_groups = (
            Payment.objects
            .filter(
                status=Payment.PaymentStatus.SUCCESS,
                payment_type__in=(
                    Payment.PaymentType.SUBSCRIPTION,
                    Payment.PaymentType.SUBSCRIPTION_UPGRADE,
                    Payment.PaymentType.SUBSCRIPTION_DOWNGRADE,
                ),
            )
            .values("currency")
            .annotate(revenue_total=Sum("amount"))
            .order_by("currency")
        )

        return subscriptions, counts, revenue_groups
