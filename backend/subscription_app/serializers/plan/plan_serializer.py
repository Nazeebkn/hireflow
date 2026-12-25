from rest_framework import serializers

from subscription_app.models import SubscriptionPlan


class PlanSerializer(serializers.ModelSerializer):

    class Meta:
        model = SubscriptionPlan

        fields = [
            "id",
            "name",
            "price",
            "currency",
            "billing_interval",
            "active_job_limit",
            "monthly_publication_limit",
            "monthly_ai_credit_allowance",
            "is_active",
            "created_at",
            "updated_at",
        ]

        read_only_fields = [
            "id",
            "created_at",
            "updated_at",
        ]

        validators = []