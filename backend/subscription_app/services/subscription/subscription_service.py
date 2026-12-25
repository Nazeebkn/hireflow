
from datetime import timedelta
from calendar import monthrange
import logging

from django.conf import settings
from django.core.mail import EmailMessage
from django.db import transaction

from django.core.exceptions import ValidationError
from django.utils import timezone
from company_app.models import Company
from subscription_app.models import Subscription, SubscriptionPlan
from company_app.repositories.job.job_repository import JobRepository
from subscription_app.models import SubscriptionExpiryJobClosure
from candidate_app.models import Notification
from company_app.services.notification.notification_service import (
    CompanyNotificationService,
)
from subscription_app.repositories.subscription.subscription_repository import (
    SubscriptionRepository,
)
from subscription_app.repositories.payment.subscription_payment_repository import (
    SubscriptionPaymentRepository,
)
from subscription_app.repositories.subscription.subscription_upgrade_repository import (
    SubscriptionUpgradeRepository,
)

logger = logging.getLogger(__name__)
EXPIRY_JOB_CLOSURE_EMAIL_MAX_ATTEMPTS = 5
EXPIRY_JOB_CLOSURE_EMAIL_STALE_MINUTES = 30


class SubscriptionEntitlementRequired(ValidationError):
    pass


class SubscriptionService:

    @staticmethod
    def _get_company_for_user(user):

        if user is None or not getattr(user, "is_authenticated", False):
            raise ValidationError("Authentication is required.")

        if not getattr(user, "pk", None):
            raise ValidationError("Invalid authenticated user.")

        if getattr(user, "role", None) != "COMPANY":
            raise ValidationError("Only company users can access subscriptions.")

        company = SubscriptionRepository.get_company_by_user_id(
            user_id=user.pk
        )

        if company is None:
            raise ValidationError(
                "Company profile not found for this user."
            )

        return company

    @staticmethod
    def _validate_positive_id(value, field_name):
        if isinstance(value, bool):
            raise ValidationError(f"Invalid {field_name}.")

        if isinstance(value, int):
            validated_id = value
        elif isinstance(value, str) and value.isdecimal():
            validated_id = int(value)
        else:
            raise ValidationError(f"Invalid {field_name}.")

        if validated_id <= 0:
            raise ValidationError(f"Invalid {field_name}.")

        return validated_id

    @staticmethod
    def get_company_checkout_block_reason(
        company_id,
        exclude_subscription_id=None,
    ):
        recovery = SubscriptionUpgradeRepository.get_recovery_for_company(
            company_id,
            for_update=True,
        )
        if recovery is not None:
            return (
                "A captured subscription payment requires support review."
            )

        if (
            SubscriptionUpgradeRepository
            .has_captured_payment_needing_recovery_for_company(company_id)
        ):
            return (
                "A captured upgrade payment is awaiting recovery review. "
            )

        order_recovery = (
            SubscriptionUpgradeRepository
            .get_open_order_creation_recovery_for_company(
                company_id,
                for_update=True,
            )
        )
        if order_recovery is not None:
            return (
                "A payment order attempt is unresolved and requires support "
                "review before another checkout can be created."
            )

        upgrades = (
            SubscriptionUpgradeRepository.get_open_upgrades_for_company(
                company_id,
                exclude_subscription_id=exclude_subscription_id,
                for_update=True,
            )
        )
        if upgrades:
            return "An unresolved upgrade payment requires review. "
        return ""

    @staticmethod
    @transaction.atomic
    def create_subscription(user, plan_id):
        company = SubscriptionService._get_company_for_user(user)

        plan_id = SubscriptionService._validate_positive_id(
            plan_id,
            "subscription plan",
        )

        pending_subscription = (
            SubscriptionRepository
            .get_pending_subscription_for_company_for_update(company.pk)
        )
        checkout_block_reason = (
            SubscriptionService.get_company_checkout_block_reason(
                company.pk
            )
        )
        if checkout_block_reason:
            raise ValidationError(
                f"{checkout_block_reason} Resolve it before checkout."
            )

        active_subscription = (
            SubscriptionRepository.get_active_subscription_for_update(
                company.pk
            )
        )
        if active_subscription is not None:
            raise ValidationError(
                "The company already has an active subscription. "
                "Use the plan upgrade flow instead."
            )
        if (
            pending_subscription is not None
            and pending_subscription.plan_id != plan_id
            and SubscriptionPaymentRepository
            .has_pending_subscription_payment_attempt(
                subscription_id=pending_subscription.pk,
                company_id=company.pk,
            )
        ):
            raise ValidationError(
                "A pending payment exists for this subscription. "
                "Resolve it before selecting a different plan."
            )

        subscription = SubscriptionRepository.get_or_create_pending_subscription(
            company=company,
            plan_id=plan_id,
        )

        if subscription is None:
            raise ValidationError(
                "The selected subscription plan does not exist or is inactive."
            )

        return subscription

    @staticmethod
    def get_company_subscription(user, subscription_id):
        company = SubscriptionService._get_company_for_user(user)

        subscription_id = SubscriptionService._validate_positive_id(
            subscription_id,
            "subscription ID",
        )

        subscription = SubscriptionRepository.get_by_id_for_company(
            subscription_id=subscription_id,
            company_id=company.pk,
        )

        if subscription is None:
            raise ValidationError("Subscription not found.")

        return subscription

    @staticmethod
    def get_company_subscriptions(user):
        company = SubscriptionService._get_company_for_user(user)

        return SubscriptionRepository.get_company_subscriptions(
            company_id=company.pk,
        )

    @staticmethod
    def get_active_subscription(user):
        company = SubscriptionService._get_company_for_user(user)

        return SubscriptionRepository.get_active_subscription(
            company_id=company.pk,
        )

    @staticmethod
    def has_valid_subscription_for_company(company_id):
        if not company_id:
            return False

        return (
            SubscriptionRepository.get_entitled_subscription(
                company_id=company_id,
                current_time=timezone.now(),
            )
            is not None
        )

    @staticmethod
    def require_subscription_entitlement(company_id):
        subscription = (
            SubscriptionRepository.get_entitled_subscription(
                company_id=company_id,
                current_time=timezone.now(),
            )
        )
        if subscription is None:
            raise SubscriptionEntitlementRequired(
                "An active subscription is required for this operation.",
                code="SUBSCRIPTION_REQUIRED",
            )

        return subscription

    @staticmethod
    def require_subscription_entitlement_for_update(company_id):
        subscription = (
            SubscriptionRepository.get_entitled_subscription_for_update(
                company_id=company_id,
                current_time=timezone.now(),
            )
        )
        if subscription is None:
            raise SubscriptionEntitlementRequired(
                "An active subscription is required for this operation.",
                code="SUBSCRIPTION_REQUIRED",
            )

        return subscription

    @staticmethod
    def _get_billing_period_end(start_date, billing_interval):
        if billing_interval == SubscriptionPlan.BillingInterval.MONTHLY:
            year = start_date.year + (1 if start_date.month == 12 else 0)
            month = 1 if start_date.month == 12 else start_date.month + 1
            day = min(start_date.day, monthrange(year, month)[1])
            return start_date.replace(year=year, month=month, day=day)

        if billing_interval == SubscriptionPlan.BillingInterval.YEARLY:
            year = start_date.year + 1
            day = min(
                start_date.day,
                monthrange(year, start_date.month)[1],
            )
            return start_date.replace(year=year, day=day)

        raise ValidationError("The subscription billing interval is invalid.")

    @staticmethod
    def activate_pending_subscription(
        subscription,
        subscription_version,
        payment_amount,
        payment_currency,
        activated_at,
    ):
        if subscription.status != Subscription.SubscriptionStatus.PENDING:
            raise ValidationError(
                "Only a pending subscription can be activated."
            )

        if subscription.selection_version != subscription_version:
            raise ValidationError(
                "The pending subscription selection has changed."
            )

        if (
            subscription.plan_price != payment_amount
            or (subscription.plan_currency or "").strip().upper()
            != (payment_currency or "").strip().upper()
        ):
            raise ValidationError(
                "Payment details do not match the subscription plan."
            )

        if (
            subscription.cancel_at_period_end
            or subscription.cancellation_requested_at is not None
        ):
            raise ValidationError(
                "The pending subscription has an invalid cancellation state."
            )

        active_subscription = (
            SubscriptionRepository.get_active_subscription_for_update(
                company_id=subscription.company_id,
            )
        )
        if active_subscription is not None:
            raise ValidationError(
                "The company already has an active subscription."
            )

        end_date = SubscriptionService._get_billing_period_end(
            start_date=activated_at,
            billing_interval=subscription.billing_interval,
        )
        return SubscriptionRepository.activate_subscription(
            subscription=subscription,
            start_date=activated_at,
            end_date=end_date,
        )

    @staticmethod
    def expire_due_subscriptions():
        from subscription_app.repositories.subscription.subscription_downgrade_repository import (
            SubscriptionDowngradeRepository,
        )
        from subscription_app.services.subscription.subscription_downgrade_service import (
            SubscriptionDowngradeService,
        )

        current_time = timezone.now()
        subscription_ids = (
            SubscriptionRepository.get_due_active_subscription_ids(
                current_time=current_time,
            )
        )
        expired_count = 0

        for subscription_id in subscription_ids:
            company_id = Subscription.objects.filter(
                pk=subscription_id
            ).values_list("company_id", flat=True).first()
            if company_id is None:
                continue
            with transaction.atomic():
                Company.objects.select_for_update().get(pk=company_id)
                subscription = (
                    SubscriptionRepository
                    .get_due_active_subscription_for_update(
                        subscription_id=subscription_id,
                        current_time=timezone.now(),
                    )
                )
                if subscription is None:
                    continue

                due_downgrade = (
                    SubscriptionDowngradeRepository
                    .get_due_for_subscription(
                        subscription.pk,
                        timezone.now(),
                    )
                )
                if due_downgrade is not None:
                    SubscriptionDowngradeService.apply_due_downgrade(
                        due_downgrade.pk
                    )
                    subscription.refresh_from_db()
                    if (
                        subscription.status
                        == Subscription.SubscriptionStatus.ACTIVE
                        and subscription.end_date is not None
                        and subscription.end_date > timezone.now()
                    ):
                        continue

                expired_at = timezone.now()
                job_titles = (
                    JobRepository.close_published_jobs_for_company(
                        company_id=subscription.company_id,
                        closed_at=expired_at,
                    )
                )
                email_status = (
                    SubscriptionExpiryJobClosure.EmailDeliveryStatus.PENDING
                    if job_titles
                    else (
                        SubscriptionExpiryJobClosure
                        .EmailDeliveryStatus.NOT_REQUIRED
                    )
                )
                SubscriptionRepository.create_expiry_job_closure(
                    subscription_id=subscription.pk,
                    job_titles=job_titles,
                    closed_at=expired_at,
                    email_status=email_status,
                )
                SubscriptionRepository.mark_subscription_expired(
                    subscription=subscription,
                )
                expired_count += 1

        return expired_count

    @staticmethod
    def process_expiry_notifications():
        current_time = timezone.now()
        subscription_ids = (
            SubscriptionRepository.get_expiry_notification_candidate_ids(
                current_time=current_time,
                reminder_cutoff=current_time + timedelta(days=7),
            )
        )

        created_count = 0
        for subscription_id in subscription_ids:
            if SubscriptionService._process_expiry_notification(
                subscription_id
            ):
                created_count += 1

        return created_count

    @staticmethod
    def process_expiry_job_closure_emails():
        current_time = timezone.now()
        SubscriptionRepository.recover_stale_expiry_job_closure_email_deliveries(
            stale_before=(
                current_time
                - timedelta(
                    minutes=EXPIRY_JOB_CLOSURE_EMAIL_STALE_MINUTES,
                )
            ),
            current_time=current_time,
        )
        delivery_ids = (
            SubscriptionRepository
            .get_expiry_job_closure_email_candidate_ids(
                max_attempts=EXPIRY_JOB_CLOSURE_EMAIL_MAX_ATTEMPTS,
            )
        )

        processed_count = 0
        for delivery_id in delivery_ids:
            if SubscriptionService._process_expiry_job_closure_email(
                delivery_id
            ):
                processed_count += 1
        return processed_count

    @staticmethod
    def _process_expiry_job_closure_email(delivery_id):
        with transaction.atomic():
            delivery = (
                SubscriptionRepository
                .get_expiry_job_closure_email_for_update(delivery_id)
            )
            if (
                delivery is None
                or delivery.email_status
                not in (
                    SubscriptionExpiryJobClosure
                    .EmailDeliveryStatus.PENDING,
                    SubscriptionExpiryJobClosure
                    .EmailDeliveryStatus.FAILED,
                )
                or delivery.email_attempt_count
                >= EXPIRY_JOB_CLOSURE_EMAIL_MAX_ATTEMPTS
            ):
                return False

            SubscriptionRepository.mark_expiry_job_closure_email_preparing(
                delivery=delivery,
                attempted_at=timezone.now(),
            )
            recipient = delivery.subscription.company.user.email
            if not recipient:
                message = (
                    "Company user has no email address for subscription "
                    "expiry notification."
                )
                SubscriptionRepository.finish_expiry_job_closure_email(
                    delivery=delivery,
                    status=(
                        SubscriptionExpiryJobClosure
                        .EmailDeliveryStatus.FAILED
                    ),
                    failure_message=message,
                )
                logger.error(
                    "subscription_expiry_job_closure_email_missing_recipient",
                    extra={"delivery_id": delivery_id},
                )
                return True

            company_name = delivery.subscription.company.company_name
            job_titles = list(delivery.job_titles)
            closed_at = delivery.closed_at

        try:
            job_list = "\n".join(f"- {title}" for title in job_titles)
            expired_at_text = timezone.localtime(closed_at).strftime(
                "%B %d, %Y"
            )
            email = EmailMessage(
                subject="Subscription expired: published jobs closed",
                body=(
                    f"Hello {company_name},\n\n"
                    f"Your subscription expired on {expired_at_text}. "
                    "The following published jobs were automatically "
                    f"closed:\n\n{job_list}\n\n"
                    "You can purchase a new subscription and republish "
                    "eligible jobs.\n\n"
                    "HireFlow"
                ),
                from_email=settings.DEFAULT_FROM_EMAIL,
                to=[recipient],
            )

            with transaction.atomic():
                delivery = (
                    SubscriptionRepository
                    .get_expiry_job_closure_email_for_update(delivery_id)
                )
                if (
                    delivery is None
                    or delivery.email_status
                    != SubscriptionExpiryJobClosure
                    .EmailDeliveryStatus.PREPARING
                ):
                    return False
                SubscriptionRepository.mark_expiry_job_closure_email_sending(
                    delivery
                )

            sent_count = email.send(fail_silently=False)
            if sent_count > 0:
                with transaction.atomic():
                    delivery = (
                        SubscriptionRepository
                        .get_expiry_job_closure_email_for_update(delivery_id)
                    )
                    if delivery is None:
                        return False
                    SubscriptionRepository.finish_expiry_job_closure_email(
                        delivery=delivery,
                        status=(
                            SubscriptionExpiryJobClosure
                            .EmailDeliveryStatus.DELIVERED
                        ),
                        delivered_at=timezone.now(),
                    )
                return True

            with transaction.atomic():
                delivery = (
                    SubscriptionRepository
                    .get_expiry_job_closure_email_for_update(delivery_id)
                )
                if delivery is not None:
                    SubscriptionRepository.finish_expiry_job_closure_email(
                        delivery=delivery,
                        status=(
                            SubscriptionExpiryJobClosure
                            .EmailDeliveryStatus.FAILED
                        ),
                        failure_message=(
                            "Email backend did not confirm delivery."
                        ),
                    )
            logger.error(
                "subscription_expiry_job_closure_email_not_sent",
                extra={"delivery_id": delivery_id},
            )
            return True
        except Exception as error:
            with transaction.atomic():
                delivery = (
                    SubscriptionRepository
                    .get_expiry_job_closure_email_for_update(delivery_id)
                )
                if delivery is not None:
                    email_attempted = (
                        delivery.email_status
                        == SubscriptionExpiryJobClosure
                        .EmailDeliveryStatus.SENDING
                    )
                    SubscriptionRepository.finish_expiry_job_closure_email(
                        delivery=delivery,
                        status=(
                            SubscriptionExpiryJobClosure
                            .EmailDeliveryStatus.UNKNOWN
                            if email_attempted
                            else SubscriptionExpiryJobClosure
                            .EmailDeliveryStatus.FAILED
                        ),
                        failure_message=(
                            "Email delivery could not be confirmed. Verify "
                            "receipt before retrying."
                            if email_attempted
                            else "Email preparation failed before sending."
                        ),
                    )
            logger.exception(
                "subscription_expiry_job_closure_email_failed",
                extra={
                    "delivery_id": delivery_id,
                    "error_type": type(error).__name__,
                },
            )
            return True

    @staticmethod
    def _process_expiry_notification(subscription_id):
        with transaction.atomic():
            subscription = (
                SubscriptionRepository
                .get_expiry_notification_subscription_for_update(
                    subscription_id=subscription_id,
                )
            )
            if subscription is None:
                return False

            current_time = timezone.now()
            if (
                subscription.status
                == Subscription.SubscriptionStatus.ACTIVE
            ):
                if subscription.cancel_at_period_end:
                    return False

                if (
                    subscription.end_date is None
                    or subscription.end_date <= current_time
                ):
                    return False

                remaining = subscription.end_date - current_time
                reminders = (
                    (
                        7,
                        "7_days",
                        "expiry_reminder_7d_sent_at",
                        "Your subscription expires in 7 days.",
                    ),
                    (
                        3,
                        "3_days",
                        "expiry_reminder_3d_sent_at",
                        "Your subscription expires in 3 days.",
                    ),
                    (
                        1,
                        "1_day",
                        "expiry_reminder_1d_sent_at",
                        "Your subscription expires tomorrow.",
                    ),
                )

                for days, milestone, sent_field, message in reminders:
                    if not (
                        timedelta(days=days - 1)
                        < remaining
                        <= timedelta(days=days)
                    ):
                        continue
                    if getattr(subscription, sent_field) is not None:
                        return False

                    CompanyNotificationService.create_notification(
                        user=subscription.company.user,
                        notification_type=(
                            Notification.NotificationType
                            .COMPANY_SUBSCRIPTION_EXPIRY_REMINDER
                        ),
                        title="Subscription expiry reminder",
                        message=message,
                    )
                    SubscriptionRepository.mark_expiry_notification_sent(
                        subscription=subscription,
                        milestone=milestone,
                        sent_at=current_time,
                    )
                    return True

                return False

            if (
                subscription.status
                == Subscription.SubscriptionStatus.EXPIRED
                and subscription.expired_notification_sent_at is None
            ):
                closure = SubscriptionRepository.get_expiry_job_closure(
                    subscription_id=subscription.pk,
                )
                job_titles = (
                    closure.job_titles if closure is not None else []
                )
                if job_titles:
                    closed_jobs = "\n".join(
                        f"- {title}" for title in job_titles
                    )
                    message = (
                        "Your subscription has expired. These published "
                        "jobs were automatically closed:\n"
                        f"{closed_jobs}\n\n"
                        "You can purchase a new subscription and republish "
                        "eligible jobs."
                    )
                else:
                    message = "Your subscription has expired."

                CompanyNotificationService.create_notification(
                    user=subscription.company.user,
                    notification_type=(
                        Notification.NotificationType
                        .COMPANY_SUBSCRIPTION_EXPIRED
                    ),
                    title="Subscription expired",
                    message=message,
                )
                SubscriptionRepository.mark_expiry_notification_sent(
                    subscription=subscription,
                    milestone="expired",
                    sent_at=current_time,
                )
                return True

            return False
