from rest_framework import serializers

from subscription_app.models import Subscription


class CompanySubscriptionCancellationSerializer(serializers.ModelSerializer):
    subscription_id = serializers.IntegerField(
        source="id",
        read_only=True,
    )
    cancellation_scheduled = serializers.SerializerMethodField()
    effective_at = serializers.SerializerMethodField()
    message = serializers.SerializerMethodField()

    class Meta:
        model = Subscription
        fields = [
            "subscription_id",
            "status",
            "cancellation_scheduled",
            "cancellation_requested_at",
            "effective_at",
            "message",
        ]
        read_only_fields = fields

    def _is_cancellation_scheduled(self, subscription):
        return (
            subscription.cancel_at_period_end
            and subscription.status == Subscription.SubscriptionStatus.ACTIVE
        )

    def get_cancellation_scheduled(self, subscription):
        return self._is_cancellation_scheduled(subscription)

    def get_effective_at(self, subscription):
        if not self._is_cancellation_scheduled(subscription):
            return None
        return subscription.end_date

    def get_message(self, subscription):
        if self.context.get("reactivated"):
            return (
                "Subscription reactivated. It remains active until its "
                "existing expiry date."
            )
        if self._is_cancellation_scheduled(subscription):
            return "Cancellation is scheduled for the end of the current period."
        if subscription.status == Subscription.SubscriptionStatus.CANCELLED:
            return "The subscription is already cancelled."
        if subscription.status == Subscription.SubscriptionStatus.EXPIRED:
            return "The subscription has expired; no cancellation is scheduled."
        return "No cancellation is scheduled."
