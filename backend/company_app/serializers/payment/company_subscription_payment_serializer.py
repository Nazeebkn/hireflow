from rest_framework import serializers

from subscription_app.models import (
    Payment,
    Subscription,
    SubscriptionDowngrade,
)
from subscription_app.models import SubscriptionUpgrade


class CreateCompanySubscriptionOrderSerializer(serializers.Serializer):
    plan_id = serializers.IntegerField(
        min_value=1,
        required=True,
        error_messages={
            "required": "Subscription plan ID is required.",
            "invalid": "Subscription plan ID must be a valid integer.",
            "min_value": "Subscription plan ID must be greater than zero.",
        },
    )
    is_upgrade = serializers.BooleanField(
        required=False,
        default=False,
    )
    upgrade_quote_token = serializers.CharField(
        required=False,
        allow_blank=False,
        max_length=2000,
    )


class SubscriptionUpgradePlanSnapshotSerializer(serializers.Serializer):
    id = serializers.IntegerField(required=False)
    name = serializers.CharField()
    price = serializers.DecimalField(max_digits=10, decimal_places=2)
    currency = serializers.CharField()
    billing_interval = serializers.CharField()
    active_job_limit = serializers.IntegerField(required=False)
    monthly_publication_limit = serializers.IntegerField(required=False)
    monthly_ai_credit_allowance = serializers.IntegerField(required=False)


class CompanySubscriptionUpgradeQuoteRequestSerializer(serializers.Serializer):
    plan_id = serializers.IntegerField(min_value=1)


class CompanySubscriptionUpgradeQuoteResponseSerializer(serializers.Serializer):
    subscription_id = serializers.IntegerField()
    source_plan = SubscriptionUpgradePlanSnapshotSerializer()
    target_plan = SubscriptionUpgradePlanSnapshotSerializer()
    unused_value_credit = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
    )
    upgrade_amount = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
    )
    currency = serializers.CharField()
    quoted_at = serializers.DateTimeField()
    quote_token = serializers.CharField()


class SubscriptionUpgradeQuoteSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    status = serializers.ChoiceField(
        choices=SubscriptionUpgrade.UpgradeStatus.choices
    )
    subscription_id = serializers.IntegerField()
    source_plan = SubscriptionUpgradePlanSnapshotSerializer()
    target_plan = SubscriptionUpgradePlanSnapshotSerializer()
    unused_value_credit = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
    )
    upgrade_amount = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
    )
    currency = serializers.CharField()
    quoted_at = serializers.DateTimeField()


class CompanySubscriptionOrderSerializer(serializers.Serializer):
    razorpay_order_id = serializers.CharField()
    razorpay_key_id = serializers.CharField()
    amount = serializers.IntegerField()
    currency = serializers.CharField()
    payment_id = serializers.IntegerField()
    subscription_id = serializers.IntegerField()
    upgrade_quote = SubscriptionUpgradeQuoteSerializer(
        allow_null=True,
        required=False,
    )


class CompanyAICreditPackSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    description = serializers.CharField()
    credits = serializers.IntegerField(min_value=1)
    price = serializers.DecimalField(max_digits=10, decimal_places=2)
    currency = serializers.CharField()


class CompanyAICreditPurchaseOptionsSerializer(serializers.Serializer):
    packages = CompanyAICreditPackSerializer(many=True)
    monthly_ai_credits_remaining = serializers.IntegerField(min_value=0)
    purchased_ai_credits_remaining = serializers.IntegerField(min_value=0)
    total_ai_credits_remaining = serializers.IntegerField(min_value=0)


class CompanyAICreditPackOrderSerializer(serializers.Serializer):
    razorpay_order_id = serializers.CharField()
    razorpay_key_id = serializers.CharField()
    amount = serializers.IntegerField()
    currency = serializers.CharField()
    payment_id = serializers.IntegerField()
    subscription_id = serializers.IntegerField(allow_null=True)
    ai_credit_pack_name = serializers.CharField()
    ai_credit_credits = serializers.IntegerField(min_value=1)


class CompanySubscriptionRecoverySubscriptionSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    plan_id = serializers.IntegerField()
    plan_name = serializers.CharField(allow_null=True)
    plan_price = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        allow_null=True,
    )
    plan_currency = serializers.CharField(allow_null=True)
    billing_interval = serializers.CharField(allow_null=True)
    status = serializers.ChoiceField(choices=Subscription.SubscriptionStatus.choices)


class CompanySubscriptionRecoveryPaymentSerializer(serializers.Serializer):
    id = serializers.IntegerField(allow_null=True)
    status = serializers.ChoiceField(
        choices=Payment.PaymentStatus.choices,
        allow_null=True,
    )
    order_state = serializers.ChoiceField(
        choices=("READY", "UNRESOLVED", "CAPTURED", "MANUAL_REVIEW")
    )
    order = CompanySubscriptionOrderSerializer(allow_null=True)
    recovery_reason = serializers.CharField(
        allow_blank=True,
        required=False,
    )
    razorpay_order_id = serializers.CharField(
        allow_null=True,
        required=False,
    )
    razorpay_payment_id = serializers.CharField(
        allow_null=True,
        required=False,
    )


class CompanySubscriptionPaymentAttemptSerializer(serializers.Serializer):
    recovery_id = serializers.IntegerField(required=False)
    payment_id = serializers.IntegerField()
    payment_type = serializers.ChoiceField(choices=Payment.PaymentType.choices)
    payment_status = serializers.ChoiceField(
        choices=Payment.PaymentStatus.choices
    )
    order_state = serializers.ChoiceField(
        choices=("READY", "UNRESOLVED", "CAPTURED", "MANUAL_REVIEW")
    )
    razorpay_order_id = serializers.CharField(allow_null=True)
    razorpay_payment_id = serializers.CharField(allow_null=True)
    recovery_reason = serializers.CharField(allow_blank=True)


class CompanySubscriptionRecoveryResponseSerializer(serializers.Serializer):
    subscription = CompanySubscriptionRecoverySubscriptionSerializer(
        allow_null=True,
    )
    payment = CompanySubscriptionRecoveryPaymentSerializer(allow_null=True)
    upgrade_quote = SubscriptionUpgradeQuoteSerializer(allow_null=True)
    downgrade_status = serializers.ChoiceField(
        choices=SubscriptionDowngrade.DowngradeStatus.choices,
        allow_null=True,
        required=False,
    )
    payment_attempts = CompanySubscriptionPaymentAttemptSerializer(
        many=True,
        required=False,
    )
    checkout_blocked = serializers.BooleanField(required=False)
    checkout_block_reason = serializers.CharField(
        allow_blank=True,
        required=False,
    )


class CompanySubscriptionPaymentReconciliationResponseSerializer(
    serializers.Serializer
):
    result = serializers.ChoiceField(
        choices=(
            "processed",
            "pending",
            "authorized",
            "unresolved",
            "none",
            "failed",
            "activation_pending",
            "manual_review",
        )
    )
    payment_id = serializers.IntegerField(allow_null=True)
    payment_status = serializers.ChoiceField(
        choices=Payment.PaymentStatus.choices,
        allow_null=True,
    )
    subscription_id = serializers.IntegerField(allow_null=True)
    subscription_status = serializers.ChoiceField(
        choices=Subscription.SubscriptionStatus.choices,
        allow_null=True,
    )
    upgrade_status = serializers.ChoiceField(
        choices=SubscriptionUpgrade.UpgradeStatus.choices,
        allow_null=True,
        required=False,
    )
    downgrade_status = serializers.ChoiceField(
        choices=SubscriptionDowngrade.DowngradeStatus.choices,
        allow_null=True,
        required=False,
    )
    recovery_reason = serializers.CharField(
        allow_blank=True,
        required=False,
    )
    recovery_id = serializers.IntegerField(allow_null=True, required=False)
    order = CompanySubscriptionOrderSerializer(allow_null=True)


class CompanySubscriptionPaymentReconciliationRequestSerializer(
    serializers.Serializer
):
    payment_id = serializers.IntegerField(min_value=1, required=False)
    recovery_id = serializers.IntegerField(min_value=1, required=False)
    razorpay_order_id = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=False,
    )


class VerifyCompanySubscriptionPaymentSerializer(serializers.Serializer):
    razorpay_order_id = serializers.CharField(
        max_length=100,
        required=True,
    )
    razorpay_payment_id = serializers.CharField(
        max_length=100,
        required=True,
    )
    razorpay_signature = serializers.RegexField(
        regex=r"^[a-fA-F0-9]{64}$",
        required=True,
        error_messages={
            "required": "Razorpay signature is required.",
            "invalid": "Razorpay signature must be a 64-character hexadecimal value.",
        },
    )


class CompanySubscriptionPaymentVerificationResponseSerializer(
    serializers.Serializer
):
    payment_id = serializers.IntegerField()
    razorpay_order_id = serializers.CharField()
    razorpay_payment_id = serializers.CharField()
    payment_status = serializers.ChoiceField(
        choices=Payment.PaymentStatus.choices,
    )
    subscription_id = serializers.IntegerField(allow_null=True)
    subscription_status = serializers.ChoiceField(
        choices=Subscription.SubscriptionStatus.choices,
        allow_null=True,
    )
    upgrade_status = serializers.ChoiceField(
        choices=SubscriptionUpgrade.UpgradeStatus.choices,
        allow_null=True,
    )
    downgrade_status = serializers.ChoiceField(
        choices=SubscriptionDowngrade.DowngradeStatus.choices,
        allow_null=True,
        required=False,
    )
    ai_credit_pack_name = serializers.CharField(
        allow_null=True,
        required=False,
    )
    ai_credit_credits = serializers.IntegerField(
        allow_null=True,
        min_value=1,
        required=False,
    )
    purchased_credits_remaining = serializers.IntegerField(
        min_value=0,
        required=False,
    )
    total_ai_credits_remaining = serializers.IntegerField(
        min_value=0,
        required=False,
    )
    recovery_reason = serializers.CharField(
        allow_blank=True,
        required=False,
    )


class CompanySubscriptionWebhookSignatureSerializer(serializers.Serializer):
    razorpay_signature = serializers.RegexField(
        regex=r"^[a-fA-F0-9]{64}$",
        required=True,
        error_messages={
            "required": "Razorpay webhook signature is required.",
            "invalid": "Razorpay webhook signature is invalid.",
        },
    )


class CompanySubscriptionWebhookResponseSerializer(serializers.Serializer):
    result = serializers.ChoiceField(
        choices=(
            "processed",
            "ignored",
            "duplicate",
            "captured_pending",
            "manual_review",
        ),
    )
    recovery_reason = serializers.CharField(
        allow_blank=True,
        required=False,
    )
