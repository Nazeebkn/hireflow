from datetime import date

from django.utils import timezone
from rest_framework import serializers

from subscription_app.models import Subscription, SubscriptionPlan


def _default_start_date(end_date):
    month_index = end_date.year * 12 + end_date.month - 1 - 11
    year, month_index = divmod(month_index, 12)
    return date(year, month_index + 1, 1)


class AdminSubscriptionAnalyticsFiltersSerializer(serializers.Serializer):
    start_date = serializers.DateField(required=False)
    end_date = serializers.DateField(required=False)
    granularity = serializers.ChoiceField(
        choices=(("MONTHLY", "Monthly"), ("YEARLY", "Yearly")),
        default="MONTHLY",
    )
    status = serializers.ChoiceField(
        choices=Subscription.SubscriptionStatus.choices,
        allow_blank=True,
        default="",
        required=False,
    )
    plan = serializers.ChoiceField(
        choices=SubscriptionPlan.PlanType.choices,
        allow_blank=True,
        default="",
        required=False,
    )

    def validate(self, attrs):
        end_date = attrs.get("end_date") or timezone.localdate()
        start_date = attrs.get("start_date") or _default_start_date(end_date)
        if start_date > end_date:
            raise serializers.ValidationError(
                {"start_date": "Start date must be on or before end date."}
            )
        attrs["start_date"] = start_date
        attrs["end_date"] = end_date
        return attrs


class AdminSubscriptionAnalyticsDateFilterSerializer(serializers.Serializer):
    start_date = serializers.DateField()
    end_date = serializers.DateField()
    granularity = serializers.ChoiceField(
        choices=(("MONTHLY", "Monthly"), ("YEARLY", "Yearly")),
    )
    status = serializers.CharField(allow_blank=True)
    plan = serializers.CharField(allow_blank=True)


class AdminSubscriptionAnalyticsRevenueSerializer(serializers.Serializer):
    currency = serializers.CharField(max_length=3)
    amount = serializers.DecimalField(max_digits=30, decimal_places=2)


class AdminSubscriptionAnalyticsSummarySerializer(serializers.Serializer):
    total_subscriptions = serializers.IntegerField(min_value=0)
    active_subscriptions = serializers.IntegerField(min_value=0)
    expired_subscriptions = serializers.IntegerField(min_value=0)
    total_revenue = AdminSubscriptionAnalyticsRevenueSerializer(many=True)


class AdminSubscriptionAnalyticsGrowthPointSerializer(serializers.Serializer):
    period = serializers.CharField()
    count = serializers.IntegerField(min_value=0)


class AdminSubscriptionAnalyticsStatusPointSerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=Subscription.SubscriptionStatus.choices,
    )
    count = serializers.IntegerField(min_value=0)
    percentage = serializers.DecimalField(max_digits=6, decimal_places=2)


class AdminSubscriptionAnalyticsRevenuePointSerializer(serializers.Serializer):
    period = serializers.CharField()
    currency = serializers.CharField(max_length=3)
    amount = serializers.DecimalField(max_digits=30, decimal_places=2)


class AdminSubscriptionAnalyticsPlanPointSerializer(serializers.Serializer):
    plan = serializers.CharField(max_length=20)
    count = serializers.IntegerField(min_value=0)
    percentage = serializers.DecimalField(max_digits=6, decimal_places=2)


class AdminSubscriptionAnalyticsFilterOptionSerializer(serializers.Serializer):
    value = serializers.CharField(max_length=20)
    label = serializers.CharField(max_length=40)


class AdminSubscriptionAnalyticsFilterOptionsSerializer(serializers.Serializer):
    statuses = AdminSubscriptionAnalyticsFilterOptionSerializer(many=True)
    plans = AdminSubscriptionAnalyticsFilterOptionSerializer(many=True)


class AdminSubscriptionAnalyticsResponseSerializer(serializers.Serializer):
    filters = AdminSubscriptionAnalyticsDateFilterSerializer()
    summary = AdminSubscriptionAnalyticsSummarySerializer()
    subscription_growth = (
        AdminSubscriptionAnalyticsGrowthPointSerializer(many=True)
    )
    status_distribution = (
        AdminSubscriptionAnalyticsStatusPointSerializer(many=True)
    )
    revenue_trend = (
        AdminSubscriptionAnalyticsRevenuePointSerializer(many=True)
    )
    plan_distribution = (
        AdminSubscriptionAnalyticsPlanPointSerializer(many=True)
    )
    filter_options = AdminSubscriptionAnalyticsFilterOptionsSerializer()
