from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from company_app.models import Company
from company_app.repositories.subscription.company_subscription_repository import (
    CompanySubscriptionRepository,
)
from subscription_app.models import Subscription
from subscription_app.repositories.subscription.subscription_downgrade_repository import (
    SubscriptionDowngradeRepository,
)


class CompanySubscriptionCancellationService:

    @staticmethod
    def _validate_company_user(user, subscription_id):
        if not getattr(user, "is_authenticated", False):
            raise PermissionDenied("Authentication is required.")

        if getattr(user, "role", None) != "COMPANY":
            raise PermissionDenied(
                "Only company users can manage subscription cancellation."
            )

        if not getattr(user, "pk", None):
            raise PermissionDenied("Invalid authenticated user.")

        if (
            isinstance(subscription_id, bool)
            or not isinstance(subscription_id, int)
            or subscription_id <= 0
        ):
            raise ValidationError("Invalid subscription ID.")

        return user.pk

    @staticmethod
    def get_cancellation_status(user, subscription_id):
        user_id = (
            CompanySubscriptionCancellationService._validate_company_user(
                user,
                subscription_id,
            )
        )
        subscription = (
            CompanySubscriptionRepository.get_subscription_for_company(
                subscription_id=subscription_id,
                user_id=user_id,
            )
        )

        if subscription is None:
            raise NotFound("Subscription not found.")

        return subscription

    @staticmethod
    @transaction.atomic
    def request_cancellation(user, subscription_id):
        user_id = (
            CompanySubscriptionCancellationService._validate_company_user(
                user,
                subscription_id,
            )
        )
        company = Company.objects.filter(user_id=user_id).first()
        if company is None:
            raise NotFound("Subscription not found.")
        Company.objects.select_for_update().get(pk=company.pk)
        subscription = (
            CompanySubscriptionRepository
            .get_subscription_for_company_for_update(
                subscription_id=subscription_id,
                user_id=user_id,
            )
        )

        if subscription is None:
            raise NotFound("Subscription not found.")

        if subscription.status in (
            Subscription.SubscriptionStatus.CANCELLED,
            Subscription.SubscriptionStatus.EXPIRED,
        ):
            raise ValidationError(
                "Cancelled or expired subscriptions cannot be cancelled."
            )

        if subscription.status != Subscription.SubscriptionStatus.ACTIVE:
            raise ValidationError(
                "Only active subscriptions can be scheduled for cancellation."
            )

        if subscription.cancel_at_period_end:
            raise ValidationError(
                "Cancellation has already been scheduled for this subscription."
            )

        if subscription.end_date is None:
            raise ValidationError(
                "Cancellation cannot be scheduled because the subscription "
                "period end date is not set."
            )

        requested_at = timezone.now()
        if subscription.end_date <= requested_at:
            raise ValidationError(
                "Cancellation cannot be scheduled because the subscription "
                "period has already ended."
            )

        pending_downgrade = (
            SubscriptionDowngradeRepository.get_pending_for_subscription(
                subscription.pk,
                for_update=True,
            )
        )
        if pending_downgrade is not None:
            raise ValidationError(
                "Resolve the pending downgrade payment or wait for the paid "
                "downgrade to take effect before scheduling subscription "
                "cancellation."
            )

        subscription.cancel_at_period_end = True
        subscription.cancellation_requested_at = requested_at
        return CompanySubscriptionRepository.save_subscription(
            subscription,
            update_fields=[
                "cancel_at_period_end",
                "cancellation_requested_at",
                "updated_at",
            ],
        )

    @staticmethod
    @transaction.atomic
    def reactivate_subscription(user, subscription_id):
        user_id = (
            CompanySubscriptionCancellationService._validate_company_user(
                user,
                subscription_id,
            )
        )
        company = Company.objects.filter(user_id=user_id).first()
        if company is None:
            raise NotFound("Subscription not found.")
        Company.objects.select_for_update().get(pk=company.pk)

        subscription = (
            CompanySubscriptionRepository
            .get_subscription_for_company_for_update(
                subscription_id=subscription_id,
                user_id=user_id,
            )
        )
        if subscription is None:
            raise NotFound("Subscription not found.")

        if subscription.status != Subscription.SubscriptionStatus.ACTIVE:
            raise ValidationError(
                "Only active subscriptions can be reactivated."
            )

        if not subscription.cancel_at_period_end:
            raise ValidationError(
                "No scheduled cancellation exists for this subscription."
            )

        cancellation_requested_at = subscription.cancellation_requested_at
        if cancellation_requested_at is None:
            raise ValidationError(
                "The cancellation timestamp is missing; reactivation is "
                "unavailable."
            )

        current_time = timezone.now()
        if subscription.end_date is None:
            raise ValidationError(
                "The subscription expiry date is not set; reactivation is "
                "unavailable."
            )
        if subscription.end_date <= current_time:
            raise ValidationError(
                "The subscription has expired; reactivation is unavailable."
            )

        if current_time >= cancellation_requested_at + timedelta(hours=24):
            raise ValidationError(
                "The 24-hour reactivation window has expired."
            )

        subscription.cancel_at_period_end = False
        subscription.cancellation_requested_at = None
        return CompanySubscriptionRepository.save_subscription(
            subscription,
            update_fields=[
                "cancel_at_period_end",
                "cancellation_requested_at",
            ],
        )
