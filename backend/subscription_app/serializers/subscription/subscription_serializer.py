
from django.utils import timezone
from rest_framework import serializers

from company_app.models import Job
from subscription_app.models import (
    AICreditWallet,
    CompanySubscriptionUsage,
    Subscription,
)
from subscription_app.services.subscription.subscription_renewal_service import (
    SubscriptionRenewalService,
)


class CreateSubscriptionSerializer(serializers.Serializer):
    plan_id = serializers.IntegerField(
        min_value=1,
        required=True,
        error_messages={
            "required": "Subscription plan ID is required.",
            "invalid": "Subscription plan ID must be a valid integer.",
            "min_value": "Subscription plan ID must be greater than zero.",
        },
    )


class SubscriptionSerializer(serializers.ModelSerializer):
    plan_name = serializers.CharField(read_only=True)
    usage = serializers.SerializerMethodField()
    plan_price = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        read_only=True,
    )

    class Meta:
        model = Subscription
        fields = [
            "id",
            "plan_name",
            "plan_price",
            "plan_currency",
            "billing_interval",
            "active_job_limit",
            "monthly_publication_limit",
            "monthly_ai_credit_allowance",
            "status",
            "start_date",
            "end_date",
            "usage",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_usage(self, subscription):
        active_jobs = Job.objects.filter(
            company_id=subscription.company_id,
            status=Job.JobStatus.PUBLISHED,
        ).count()

        usage = None
        if (
            subscription.start_date is not None
            and subscription.end_date is not None
        ):
            usage = CompanySubscriptionUsage.objects.filter(
                subscription=subscription,
                period_start=subscription.start_date,
                period_end=subscription.end_date,
            ).first()

        current_time = timezone.now()
        if (
            subscription.status == Subscription.SubscriptionStatus.ACTIVE
            and subscription.start_date is not None
            and subscription.end_date is not None
            and subscription.start_date <= current_time
            < subscription.end_date
        ):
            SubscriptionRenewalService.ensure_current_monthly_credit_allowance(
                subscription,
                current_time,
            )

        wallet = AICreditWallet.objects.filter(
            company_id=subscription.company_id
        ).first()
        monthly_allowance = (
            subscription.monthly_ai_credit_allowance or 0
        )
        monthly_credits = (
            wallet.monthly_credits_remaining if wallet is not None else 0
        )
        monthly_credits = min(monthly_credits, monthly_allowance)
        monthly_credits_used = (
            monthly_allowance - monthly_credits
            if wallet is not None
            else 0
        )
        purchased_credits = (
            wallet.purchased_credits_remaining if wallet is not None else 0
        )
        return {
            "active_jobs": active_jobs,
            "publications_used": (
                usage.jobs_published if usage is not None else 0
            ),
            "monthly_ai_credits_used": monthly_credits_used,
            "monthly_ai_credits_remaining": monthly_credits,
            "purchased_ai_credits_remaining": purchased_credits,
            "total_ai_credits_remaining": (
                monthly_credits + purchased_credits
            ),
        }
