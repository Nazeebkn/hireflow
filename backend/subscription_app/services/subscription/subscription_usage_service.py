from django.core.exceptions import ValidationError
from django.utils import timezone
from subscription_app.models import CompanySubscriptionUsage
from subscription_app.services.subscription.subscription_renewal_service import (
    SubscriptionRenewalService,
)


class SubscriptionUsageService:

    @staticmethod
    def record_publication(subscription):
        if (
            subscription.start_date is None
            or subscription.end_date is None
            or subscription.end_date <= subscription.start_date
        ):
            raise ValidationError(
                "The subscription billing period could not be verified."
            )
        if subscription.monthly_publication_limit is None:
            raise ValidationError(
                "The subscription publication limit is unavailable."
            )

        usage = (
            SubscriptionRenewalService.ensure_current_billing_period(
                subscription,
                timezone.now(),
            )
        )
        usage = (
            CompanySubscriptionUsage.objects
            .select_for_update()
            .get(pk=usage.pk)
        )
        if usage.jobs_published >= subscription.monthly_publication_limit:
            raise ValidationError(
                "The subscription's monthly job publication limit has "
                "been reached."
            )

        usage.jobs_published += 1
        usage.save(update_fields=["jobs_published", "updated_at"])
        return usage
