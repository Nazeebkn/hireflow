from rest_framework import serializers

from subscription_app.models import Subscription


class AdminAllCompanySubscriptionsPaginationSerializer(serializers.Serializer):
    page = serializers.IntegerField(
        min_value=1,
        max_value=2147483647,
        default=1,
        required=False,
    )
    page_size = serializers.IntegerField(
        min_value=1,
        max_value=100,
        default=20,
        required=False,
    )


class AdminCompanySubscriptionRowSerializer(serializers.Serializer):
    company_name = serializers.CharField(allow_null=True)
    subscription_id = serializers.IntegerField()
    plan_name = serializers.CharField(allow_null=True)
    billing_interval = serializers.CharField(allow_null=True)
    status = serializers.ChoiceField(choices=Subscription.SubscriptionStatus.choices)
    start_date = serializers.DateTimeField(allow_null=True)
    current_period_start = serializers.DateTimeField(allow_null=True)
    current_period_end = serializers.DateTimeField(allow_null=True)
    next_billing_date = serializers.DateTimeField(allow_null=True)
    cancel_at_period_end = serializers.BooleanField()
    cancellation_requested_at = serializers.DateTimeField(allow_null=True)
    amount = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        allow_null=True,
    )
    currency = serializers.CharField(allow_null=True)


class AdminSubscriptionStatusActionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(
        choices=(("SCHEDULE_CANCELLATION", "Schedule cancellation"),),
    )


class AdminSubscriptionTotalRevenueSerializer(serializers.Serializer):
    currency = serializers.CharField(max_length=3)
    amount = serializers.DecimalField(
        max_digits=24,
        decimal_places=2,
    )


class AdminCompanySubscriptionsSummarySerializer(serializers.Serializer):
    total_subscriptions = serializers.IntegerField(min_value=0)
    active_subscriptions = serializers.IntegerField(min_value=0)
    expired_subscriptions = serializers.IntegerField(min_value=0)
    total_revenue = AdminSubscriptionTotalRevenueSerializer(many=True)


class AdminAllCompanySubscriptionsResponseSerializer(serializers.Serializer):
    subscriptions = AdminCompanySubscriptionRowSerializer(many=True)
    summary = AdminCompanySubscriptionsSummarySerializer()
    total_count = serializers.IntegerField(min_value=0)
    current_page = serializers.IntegerField(min_value=1)
    page_size = serializers.IntegerField(min_value=1)
    total_pages = serializers.IntegerField(min_value=0)
