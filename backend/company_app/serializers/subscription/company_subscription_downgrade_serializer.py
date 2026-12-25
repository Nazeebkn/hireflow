from rest_framework import serializers

from subscription_app.models import SubscriptionDowngrade


class CompanySubscriptionDowngradeRequestSerializer(serializers.Serializer):
    plan_id = serializers.IntegerField(
        min_value=1,
        required=True,
        error_messages={
            "required": "Subscription plan ID is required.",
            "invalid": "Subscription plan ID must be a valid integer.",
            "min_value": "Subscription plan ID must be greater than zero.",
        },
    )


class CompanySubscriptionDowngradeSerializer(serializers.ModelSerializer):
    source_plan = serializers.SerializerMethodField()
    target_plan = serializers.SerializerMethodField()
    payment_id = serializers.IntegerField(read_only=True, allow_null=True)
    payment_status = serializers.SerializerMethodField()
    payment_verified_at = serializers.DateTimeField(
        source="payment.paid_at",
        read_only=True,
        allow_null=True,
    )
    payment_amount = serializers.DecimalField(
        source="payment.amount",
        max_digits=10,
        decimal_places=2,
        read_only=True,
        allow_null=True,
    )
    payment_currency = serializers.CharField(
        source="payment.currency",
        read_only=True,
        allow_null=True,
    )
    requested_at = serializers.DateTimeField(
        source="created_at",
        read_only=True,
    )

    class Meta:
        model = SubscriptionDowngrade
        fields = [
            "id",
            "subscription_id",
            "status",
            "payment_id",
            "payment_status",
            "payment_verified_at",
            "payment_amount",
            "payment_currency",
            "source_plan",
            "target_plan",
            "effective_at",
            "requested_at",
            "applied_at",
            "cancelled_at",
            "invalidated_at",
            "resolution_reason",
        ]
        read_only_fields = fields

    def get_source_plan(self, downgrade):
        return {
            "id": downgrade.source_plan_id,
            "name": downgrade.source_plan_name,
            "price": downgrade.source_plan_price,
            "currency": downgrade.source_plan_currency,
            "billing_interval": downgrade.source_billing_interval,
        }

    def get_payment_status(self, downgrade):
        return downgrade.payment.status if downgrade.payment_id else None

    def get_target_plan(self, downgrade):
        return {
            "id": downgrade.target_plan_id,
            "name": downgrade.target_plan_name,
            "price": downgrade.target_plan_price,
            "currency": downgrade.target_plan_currency,
            "billing_interval": downgrade.target_billing_interval,
            "active_job_limit": downgrade.target_active_job_limit,
            "monthly_publication_limit": (
                downgrade.target_monthly_publication_limit
            ),
            "monthly_ai_credit_allowance": (
                downgrade.target_monthly_ai_credit_allowance
            ),
        }
