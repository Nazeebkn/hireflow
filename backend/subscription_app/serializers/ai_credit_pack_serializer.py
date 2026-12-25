from decimal import Decimal

from rest_framework import serializers

from subscription_app.models import AICreditPack
from subscription_app.services.payment.subscription_payment_service import (
    SubscriptionPaymentService,
)


class AICreditPackSerializer(serializers.ModelSerializer):
    name = serializers.CharField(max_length=100, trim_whitespace=True)
    description = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
    )
    credits = serializers.IntegerField(min_value=1, max_value=2147483647)
    price = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.01"),
    )
    currency = serializers.RegexField(r"^[A-Z]{3}$", max_length=3)
    is_active = serializers.BooleanField(required=False)
    purchase_count = serializers.SerializerMethodField()
    can_delete = serializers.SerializerMethodField()

    class Meta:
        model = AICreditPack
        fields = [
            "id",
            "name",
            "description",
            "credits",
            "price",
            "currency",
            "is_active",
            "created_at",
            "updated_at",
            "purchase_count",
            "can_delete",
        ]
        read_only_fields = [
            "id",
            "created_at",
            "updated_at",
            "purchase_count",
            "can_delete",
        ]

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError(
                "Package name cannot be empty."
            )
        return value

    def validate(self, attrs):
        price = attrs.get(
            "price",
            self.instance.price if self.instance is not None else None,
        )
        currency = attrs.get(
            "currency",
            self.instance.currency if self.instance is not None else None,
        )
        if price is not None and currency is not None:
            try:
                SubscriptionPaymentService.get_minor_amount(
                    price,
                    currency,
                    field_name="price",
                )
            except serializers.ValidationError as error:
                raise serializers.ValidationError(error.detail) from error
        return attrs

    def get_purchase_count(self, pack):
        return pack.payment_records.count()

    def get_can_delete(self, pack):
        return not pack.payment_records.exists()
