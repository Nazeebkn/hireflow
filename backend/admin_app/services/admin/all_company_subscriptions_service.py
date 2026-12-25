from django.core.exceptions import ObjectDoesNotExist
from django.utils import timezone
from rest_framework.exceptions import NotFound

from company_app.services.subscription.company_subscription_cancellation_service import (
    CompanySubscriptionCancellationService,
)
from admin_app.repositories.admin.all_company_subscriptions_repository import (
    AdminAllCompanySubscriptionsRepository,
)
from subscription_app.models import Subscription


class AdminAllCompanySubscriptionsService:
    @staticmethod
    def schedule_cancellation(subscription_id):
        subscription = (
            AdminAllCompanySubscriptionsRepository
            .get_subscription_for_status_action(subscription_id)
        )
        if subscription is None:
            raise NotFound("Subscription not found.")

        try:
            company_user = subscription.company.user
        except ObjectDoesNotExist as error:
            raise NotFound("Subscription not found.") from error

        return CompanySubscriptionCancellationService.request_cancellation(
            user=company_user,
            subscription_id=subscription_id,
        )

    @staticmethod
    def get_subscriptions(page=1, page_size=20):
        subscriptions, counts, revenue_groups = (
            AdminAllCompanySubscriptionsRepository.get_subscriptions_and_summary(
                page=page,
                page_size=page_size,
            )
        )
        rows = []
        total_revenue = [
            {"currency": group["currency"], "amount": group["revenue_total"]}
            for group in revenue_groups
            if group["currency"] and group["revenue_total"] is not None
        ]

        for subscription in subscriptions:
            try:
                company_name = subscription.company.company_name
            except ObjectDoesNotExist:
                company_name = None

            try:
                plan = subscription.plan
            except ObjectDoesNotExist:
                plan = None

            plan_name = subscription.plan_name or (
                plan.name if plan is not None else None
            )
            billing_interval = subscription.billing_interval or (
                plan.billing_interval if plan is not None else None
            )
            amount = (
                subscription.plan_price
                if subscription.plan_price is not None
                else (plan.price if plan is not None else None)
            )
            currency = subscription.plan_currency or (
                plan.currency if plan is not None else None
            )
            next_billing_date = None
            if (
                subscription.status == Subscription.SubscriptionStatus.ACTIVE
                and not subscription.cancel_at_period_end
                and subscription.end_date is not None
                and subscription.end_date > timezone.now()
            ):
                next_billing_date = subscription.end_date

            rows.append({
                "company_name": company_name,
                "subscription_id": subscription.pk,
                "plan_name": plan_name,
                "billing_interval": billing_interval,
                "status": subscription.status,
                "start_date": subscription.start_date,
                "current_period_start": subscription.start_date,
                "current_period_end": subscription.end_date,
                "next_billing_date": next_billing_date,
                "cancel_at_period_end": subscription.cancel_at_period_end,
                "cancellation_requested_at": (
                    subscription.cancellation_requested_at
                ),
                "amount": amount,
                "currency": currency,
            })

        return {
            "subscriptions": rows,
            "summary": {
                "total_subscriptions": counts["total_count"],
                "active_subscriptions": counts["active_count"],
                "expired_subscriptions": counts["expired_count"],
                "total_revenue": total_revenue,
            },
            "total_count": counts["total_count"],
            "current_page": page,
            "page_size": page_size,
            "total_pages": (
                (counts["total_count"] + page_size - 1) // page_size
                if counts["total_count"]
                else 0
            ),
        }
