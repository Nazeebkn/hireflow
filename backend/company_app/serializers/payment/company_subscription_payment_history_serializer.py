from rest_framework import serializers

from subscription_app.models import Payment


class CompanySubscriptionPaymentHistoryPaginationSerializer(
    serializers.Serializer
):
    page = serializers.IntegerField(
        min_value=1,
        max_value=2_147_483_647,
        default=1,
        required=False,
    )
    page_size = serializers.IntegerField(
        min_value=1,
        max_value=100,
        default=20,
        required=False,
    )
    search = serializers.CharField(
        max_length=255,
        allow_blank=True,
        required=False,
    )
    status = serializers.ChoiceField(
        choices=Payment.PaymentStatus.choices,
        required=False,
    )
    transaction_type = serializers.ChoiceField(
        choices=(
            "NEW_SUBSCRIPTION",
            "RENEWAL",
            "UPGRADE",
            "DOWNGRADE",
            "AI_CREDIT_PACK",
        ),
        required=False,
    )
    start_date = serializers.DateField(required=False)
    end_date = serializers.DateField(required=False)

    def validate(self, attrs):
        start_date = attrs.get("start_date")
        end_date = attrs.get("end_date")
        if start_date and end_date and start_date > end_date:
            raise serializers.ValidationError(
                {"end_date": "End date must be on or after the start date."}
            )
        return attrs


class CompanySubscriptionPaymentHistoryTransactionSerializer(
    serializers.Serializer
):
    payment_id = serializers.IntegerField()
    payment_date = serializers.DateTimeField()
    payment_type = serializers.ChoiceField(choices=Payment.PaymentType.choices)
    transaction_category = serializers.ChoiceField(
        choices=(
            "NEW_SUBSCRIPTION",
            "RENEWAL",
            "UPGRADE",
            "DOWNGRADE",
            "AI_CREDIT_PACK",
        ),
        allow_null=True,
    )
    plan_name = serializers.CharField(allow_null=True, allow_blank=False)
    source_plan_name = serializers.CharField(
        allow_null=True,
        allow_blank=False,
    )
    target_plan_name = serializers.CharField(
        allow_null=True,
        allow_blank=False,
    )
    ai_credit_pack_name = serializers.CharField(
        allow_null=True,
        allow_blank=False,
    )
    ai_credit_credits = serializers.IntegerField(
        allow_null=True,
        min_value=1,
    )
    amount = serializers.DecimalField(max_digits=10, decimal_places=2)
    currency = serializers.CharField()
    status = serializers.ChoiceField(choices=Payment.PaymentStatus.choices)
    razorpay_order_id = serializers.CharField(
        allow_null=True,
        allow_blank=False,
    )
    razorpay_payment_id = serializers.CharField(
        allow_null=True,
        allow_blank=False,
    )
    invoice_available = serializers.BooleanField()


class CompanySubscriptionPaymentHistorySummarySerializer(
    serializers.Serializer
):
    today_transactions = serializers.IntegerField(min_value=0)
    total_transactions = serializers.IntegerField(min_value=0)
    successful_payments = serializers.IntegerField(min_value=0)
    pending_failed_payments = serializers.IntegerField(min_value=0)


class CompanySubscriptionPaymentHistoryResponseSerializer(
    serializers.Serializer
):
    transactions = CompanySubscriptionPaymentHistoryTransactionSerializer(
        many=True
    )
    total_count = serializers.IntegerField(min_value=0)
    current_page = serializers.IntegerField(min_value=1)
    page_size = serializers.IntegerField(min_value=1)
    total_pages = serializers.IntegerField(min_value=0)
    summary = CompanySubscriptionPaymentHistorySummarySerializer()
