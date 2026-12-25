from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from company_app.models import Company
from subscription_app.models import (
    Payment,
    Subscription,
    SubscriptionDowngrade,
    SubscriptionPlan,
    SubscriptionRenewal,
)
from subscription_app.repositories.subscription.subscription_downgrade_repository import (
    SubscriptionDowngradeRepository,
)
from subscription_app.repositories.subscription.subscription_renewal_repository import (
    SubscriptionRenewalRepository,
)
from subscription_app.repositories.subscription.subscription_repository import (
    SubscriptionRepository,
)
from subscription_app.services.payment.subscription_payment_service import (
    SubscriptionPaymentService,
)
from admin_app.services.notification.subscription_notification_service import (
    AdminSubscriptionNotificationService,
)
from subscription_app.services.payment.subscription_invoice_service import (
    SubscriptionInvoiceService,
)
from subscription_app.services.subscription.subscription_service import (
    SubscriptionService,
)
from subscription_app.services.subscription.subscription_renewal_service import (
    SubscriptionRenewalService,
)
from subscription_app.services.subscription.subscription_upgrade_service import (
    PLAN_TIER_RANK,
)


class SubscriptionDowngradeService:

    @staticmethod
    def _get_company(user, for_update=False):
        if user is None or not getattr(user, "is_authenticated", False):
            raise PermissionDenied("Authentication is required.")
        if getattr(user, "role", None) != "COMPANY":
            raise PermissionDenied(
                "Only company users can manage subscription downgrades."
            )
        if not getattr(user, "pk", None):
            raise PermissionDenied("Invalid authenticated user.")

        companies = Company.objects
        if for_update:
            companies = companies.select_for_update()
        company = companies.filter(user_id=user.pk).first()
        if company is None:
            raise NotFound("Company profile not found.")
        return company

    @staticmethod
    def _validate_subscription_id(subscription_id):
        return SubscriptionDowngradeService._validate_positive_id(
            subscription_id,
            "subscription",
        )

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
    def _get_owned_subscription(user, subscription_id, for_update=False):
        subscription_id = (
            SubscriptionDowngradeService._validate_subscription_id(
                subscription_id
            )
        )
        company = SubscriptionDowngradeService._get_company(
            user,
            for_update=for_update,
        )
        if for_update:
            subscription = SubscriptionRepository.get_subscription_for_update(
                subscription_id=subscription_id,
                company_id=company.pk,
            )
        else:
            subscription = SubscriptionRepository.get_by_id_for_company(
                subscription_id=subscription_id,
                company_id=company.pk,
            )
        if subscription is None:
            raise NotFound("Subscription not found.")
        return company, subscription

    @staticmethod
    def source_matches(subscription, downgrade):
        return (
            subscription is not None
            and subscription.company_id
            == downgrade.subscription.company_id
            and subscription.end_date == downgrade.effective_at
            and subscription.selection_version
            == downgrade.source_subscription_version
            and subscription.plan_id == downgrade.source_plan_id
            and (subscription.plan_name or subscription.plan.name)
            == downgrade.source_plan_name
            and subscription.plan_price == downgrade.source_plan_price
            and (subscription.plan_currency or "").strip().upper()
            == downgrade.source_plan_currency
            and subscription.billing_interval
            == downgrade.source_billing_interval
            and subscription.status == Subscription.SubscriptionStatus.ACTIVE
            and not subscription.cancel_at_period_end
            and subscription.cancellation_requested_at is None
        )

    @staticmethod
    def _is_verified_paid_schedule(downgrade, subscription, payment):
        return (
            payment is not None
            and payment.payment_type
            == Payment.PaymentType.SUBSCRIPTION_DOWNGRADE
            and payment.subscription_id == subscription.pk
            and payment.company_id == subscription.company_id
            and payment.subscription_version
            == downgrade.source_subscription_version
            and payment.amount == downgrade.target_plan_price
            and (payment.currency or "").strip().upper()
            == downgrade.target_plan_currency
            and payment.status == Payment.PaymentStatus.SUCCESS
            and bool(payment.razorpay_order_id)
            and bool(payment.razorpay_payment_id)
            and payment.paid_at is not None
        )

    @staticmethod
    @transaction.atomic
    def request_downgrade(user, subscription_id, target_plan_id):
        target_plan_id = SubscriptionDowngradeService._validate_positive_id(
            target_plan_id,
            "subscription plan",
        )
        company, subscription = (
            SubscriptionDowngradeService._get_owned_subscription(
                user,
                subscription_id,
                for_update=True,
            )
        )

        existing = (
            SubscriptionDowngradeRepository.get_pending_for_subscription(
                subscription.pk,
                for_update=True,
            )
        )
        if existing is not None:
            if (
                existing.target_plan_id == target_plan_id
                and existing.source_subscription_version
                == subscription.selection_version
                and existing.effective_at == subscription.end_date
                and existing.status
                == SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING
            ):
                return existing, False
            if (
                existing.status
                == SubscriptionDowngrade.DowngradeStatus.CAPTURED
            ):
                raise ValidationError(
                    "The downgrade payment is captured and awaiting "
                    "scheduling. Do not start another payment."
                )
            if (
                existing.status
                == SubscriptionDowngrade.DowngradeStatus.PENDING
            ):
                if existing.payment_id is not None:
                    linked_payment = (
                        SubscriptionDowngradeRepository.get_linked_payment(
                            existing,
                            for_update=True,
                        )
                    )
                    if SubscriptionDowngradeService._is_verified_paid_schedule(
                        existing,
                        subscription,
                        linked_payment,
                    ):
                        raise ValidationError(
                            "A paid downgrade is already scheduled for this "
                            "subscription."
                        )
                    raise ValidationError(
                        "The scheduled downgrade has linked payment evidence "
                        "that requires reconciliation. No new payment was "
                        "created."
                    )

                payment_evidence = (
                    SubscriptionDowngradeRepository
                    .get_matching_payment_evidence(
                        existing,
                        for_update=True,
                    )
                )
                if payment_evidence is not None:
                    raise ValidationError(
                        "The scheduled downgrade has matching payment "
                        "evidence that requires reconciliation. No new "
                        "payment was created."
                    )

                existing.status = (
                    SubscriptionDowngrade.DowngradeStatus.INVALIDATED
                )
                existing.invalidated_at = timezone.now()
                existing.resolution_reason = (
                    "Invalidated during a new downgrade request by company "
                    f"user {user.pk}: no linked payment or matching "
                    "downgrade payment evidence was found."
                )
                SubscriptionDowngradeRepository.save_downgrade(
                    existing,
                    update_fields=[
                        "status",
                        "invalidated_at",
                        "resolution_reason",
                        "updated_at",
                    ],
                )
                existing = None
            if existing is not None and (
                existing.status
                == SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW
            ):
                raise ValidationError(
                    "The captured downgrade payment requires support review."
                )
            if existing is not None:
                raise ValidationError(
                    "A different downgrade is already scheduled for this "
                    "subscription."
                )

        current_time = timezone.now()
        if (
            subscription.status != Subscription.SubscriptionStatus.ACTIVE
            or subscription.start_date is None
            or subscription.end_date is None
            or subscription.end_date <= current_time
            or subscription.start_date > current_time
            or subscription.plan_price is None
            or not subscription.billing_interval
        ):
            raise ValidationError(
                "A current active subscription with a valid billing period "
                "is required to schedule a downgrade."
            )
        if (
            subscription.cancel_at_period_end
            or subscription.cancellation_requested_at is not None
        ):
            raise ValidationError(
                "A downgrade cannot be scheduled while cancellation is "
                "scheduled."
            )

        pending_subscription = (
            SubscriptionRepository
            .get_pending_subscription_for_company_for_update(company.pk)
        )
        if pending_subscription is not None:
            raise ValidationError(
                "Resolve the pending subscription payment before scheduling "
                "a downgrade."
            )

        checkout_block_reason = SubscriptionService.get_company_checkout_block_reason(
            company.pk
        )
        if checkout_block_reason:
            raise ValidationError(
                f"{checkout_block_reason} Resolve it before scheduling a "
                "downgrade."
            )

        pending_renewal = (
            SubscriptionRenewalRepository.get_pending_for_subscription(
                subscription.pk,
                for_update=True,
            ).first()
        )
        if pending_renewal is not None:
            raise ValidationError(
                "Resolve the pending renewal payment before scheduling a "
                "downgrade."
            )

        target_plan = (
            SubscriptionPlan.objects
            .select_for_update()
            .filter(pk=target_plan_id, is_active=True)
            .first()
        )
        if target_plan is None:
            raise ValidationError("The selected plan is unavailable.")

        source_plan_name = subscription.plan_name or subscription.plan.name
        source_rank = PLAN_TIER_RANK.get(source_plan_name)
        target_rank = PLAN_TIER_RANK.get(target_plan.name)
        if source_rank is None or target_rank is None:
            raise ValidationError(
                "The current or selected plan has no configured tier."
            )
        if target_rank >= source_rank:
            raise ValidationError(
                "Choose a plan that is lower than your current plan."
            )
        if target_plan.billing_interval not in (
            SubscriptionPlan.BillingInterval.MONTHLY,
            SubscriptionPlan.BillingInterval.YEARLY,
        ):
            raise ValidationError(
                "The selected plan has an invalid billing interval."
            )

        target_currency = (target_plan.currency or "").strip().upper()
        SubscriptionPaymentService.get_minor_amount(
            amount=target_plan.price,
            currency=target_currency,
            field_name="target_plan_price",
        )

        payment = Payment.objects.create(
            company=company,
            subscription=subscription,
            subscription_version=subscription.selection_version,
            payment_type=Payment.PaymentType.SUBSCRIPTION_DOWNGRADE,
            amount=target_plan.price,
            currency=target_currency,
            status=Payment.PaymentStatus.PENDING,
            order_creation_status=Payment.OrderCreationStatus.RESERVED,
        )
        downgrade = SubscriptionDowngradeRepository.create_downgrade(
            payment=payment,
            subscription=subscription,
            source_plan=subscription.plan,
            target_plan=target_plan,
            requested_by=user,
            source_subscription_version=subscription.selection_version,
            source_plan_name=source_plan_name,
            source_plan_price=subscription.plan_price,
            source_plan_currency=(
                subscription.plan_currency or ""
            ).strip().upper(),
            source_billing_interval=subscription.billing_interval,
            target_plan_name=target_plan.name,
            target_plan_price=target_plan.price,
            target_plan_currency=target_currency,
            target_billing_interval=target_plan.billing_interval,
            target_active_job_limit=target_plan.active_job_limit,
            target_monthly_publication_limit=(
                target_plan.monthly_publication_limit
            ),
            target_monthly_ai_credit_allowance=(
                target_plan.monthly_ai_credit_allowance
            ),
            effective_at=subscription.end_date,
            status=SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING,
        )
        return downgrade, True

    @staticmethod
    def get_downgrade_status(user, subscription_id):
        _, subscription = (
            SubscriptionDowngradeService._get_owned_subscription(
                user,
                subscription_id,
            )
        )
        downgrade = (
            SubscriptionDowngradeRepository.get_latest_for_subscription(
                subscription.pk
            )
        )
        return subscription, downgrade

    @staticmethod
    @transaction.atomic
    def cancel_downgrade(user, subscription_id):
        _, subscription = (
            SubscriptionDowngradeService._get_owned_subscription(
                user,
                subscription_id,
                for_update=True,
            )
        )
        downgrade = (
            SubscriptionDowngradeRepository.get_pending_for_subscription(
                subscription.pk,
                for_update=True,
            )
        )
        if downgrade is None:
            latest = (
                SubscriptionDowngradeRepository
                .get_latest_for_subscription(subscription.pk)
            )
            if (
                latest is not None
                and latest.status
                == SubscriptionDowngrade.DowngradeStatus.CANCELLED
            ):
                return latest, False
            if (
                latest is not None
                and latest.status
                == SubscriptionDowngrade.DowngradeStatus.APPLIED
            ):
                raise ValidationError(
                    "An applied downgrade cannot be cancelled."
                )
            raise NotFound("No pending downgrade was found.")

        if (
            downgrade.status
            != SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING
            or downgrade.payment_id is None
            or downgrade.payment.status != Payment.PaymentStatus.PENDING
        ):
            raise ValidationError(
                "A verified downgrade payment cannot be cancelled. The paid "
                "plan change will remain scheduled."
            )

        current_time = timezone.now()
        if downgrade.effective_at <= current_time:
            raise ValidationError(
                "A downgrade cannot be cancelled on or after its effective "
                "date."
            )

        downgrade.status = SubscriptionDowngrade.DowngradeStatus.CANCELLED
        downgrade.cancelled_by = user
        downgrade.cancelled_at = current_time
        downgrade.resolution_reason = (
            "Unpaid downgrade payment attempt cancelled by the owning "
            "company user."
        )
        downgrade.payment.status = Payment.PaymentStatus.FAILED
        downgrade.payment.failure_reason = (
            "Downgrade payment attempt cancelled before verification."
        )
        downgrade.payment.save(
            update_fields=["status", "failure_reason", "updated_at"]
        )
        SubscriptionDowngradeRepository.save_downgrade(
            downgrade,
            update_fields=[
                "status",
                "cancelled_by",
                "cancelled_at",
                "resolution_reason",
                "updated_at",
            ],
        )
        return downgrade, True

    @staticmethod
    def _invalidate(downgrade, reason, current_time):
        if (
            downgrade.payment_id is not None
            and downgrade.payment.status == Payment.PaymentStatus.SUCCESS
        ):
            return SubscriptionDowngradeService._mark_manual_review(
                downgrade,
                reason
                + " The captured payment was retained for support "
                "reconciliation.",
            )
        downgrade.status = SubscriptionDowngrade.DowngradeStatus.INVALIDATED
        downgrade.invalidated_at = current_time
        downgrade.resolution_reason = reason
        SubscriptionDowngradeRepository.save_downgrade(
            downgrade,
            update_fields=[
                "status",
                "invalidated_at",
                "resolution_reason",
                "updated_at",
            ],
        )
        return downgrade

    @staticmethod
    @transaction.atomic
    def apply_due_downgrade(downgrade_id):
        downgrade_reference = (
            SubscriptionDowngradeRepository.get_by_id(downgrade_id)
        )
        if downgrade_reference is None:
            return None

        Company.objects.select_for_update().get(
            pk=downgrade_reference.subscription.company_id
        )
        subscription = SubscriptionRepository.get_subscription_for_update(
            subscription_id=downgrade_reference.subscription_id,
            company_id=downgrade_reference.subscription.company_id,
        )
        downgrade = SubscriptionDowngradeRepository.get_by_id(
            downgrade_id,
            for_update=True,
        )
        if downgrade is None:
            return None
        if downgrade.status == SubscriptionDowngrade.DowngradeStatus.APPLIED:
            payment = SubscriptionDowngradeRepository.get_linked_payment(
                downgrade,
                for_update=True,
            )
            SubscriptionInvoiceService.issue_invoice(payment)
            return downgrade
        if downgrade.status != SubscriptionDowngrade.DowngradeStatus.PENDING:
            return downgrade

        payment = downgrade.payment
        if (
            payment is None
            or payment.payment_type
            != Payment.PaymentType.SUBSCRIPTION_DOWNGRADE
            or payment.status != Payment.PaymentStatus.SUCCESS
            or not payment.razorpay_payment_id
            or payment.paid_at is None
        ):
            return SubscriptionDowngradeService._mark_manual_review(
                downgrade,
                "The scheduled downgrade has no verified payment record.",
            )

        current_time = timezone.now()
        if downgrade.effective_at > current_time:
            return downgrade
        if subscription is None:
            return SubscriptionDowngradeService._invalidate(
                downgrade,
                "The subscription no longer exists.",
                current_time,
            )

        if (
            subscription.status
            not in (
                Subscription.SubscriptionStatus.ACTIVE,
                Subscription.SubscriptionStatus.EXPIRED,
            )
            or subscription.end_date != downgrade.effective_at
            or subscription.selection_version
            != downgrade.source_subscription_version
            or subscription.plan_id != downgrade.source_plan_id
            or (subscription.plan_name or subscription.plan.name)
            != downgrade.source_plan_name
            or subscription.plan_price != downgrade.source_plan_price
            or (subscription.plan_currency or "").strip().upper()
            != downgrade.source_plan_currency
            or subscription.billing_interval
            != downgrade.source_billing_interval
            or subscription.cancel_at_period_end
            or subscription.cancellation_requested_at is not None
        ):
            return SubscriptionDowngradeService._invalidate(
                downgrade,
                "The subscription changed or is no longer eligible for the "
                "scheduled downgrade.",
                current_time,
            )

        target_plan = (
            SubscriptionPlan.objects
            .select_for_update()
            .filter(pk=downgrade.target_plan_id, is_active=True)
            .first()
        )
        if target_plan is None:
            return SubscriptionDowngradeService._invalidate(
                downgrade,
                "The target plan is no longer available.",
                current_time,
            )
        if target_plan.name != downgrade.target_plan_name:
            return SubscriptionDowngradeService._invalidate(
                downgrade,
                "The target plan tier changed after the downgrade was "
                "scheduled.",
                current_time,
            )
        if (
            target_plan.billing_interval
            != downgrade.target_billing_interval
            or (target_plan.currency or "").strip().upper()
            != downgrade.target_plan_currency
        ):
            return SubscriptionDowngradeService._invalidate(
                downgrade,
                "The target plan billing terms changed after the downgrade "
                "was paid.",
                current_time,
            )

        target_rank = PLAN_TIER_RANK.get(downgrade.target_plan_name)
        source_rank = PLAN_TIER_RANK.get(downgrade.source_plan_name)
        if (
            source_rank is None
            or target_rank is None
            or target_rank >= source_rank
        ):
            return SubscriptionDowngradeService._invalidate(
                downgrade,
                "The scheduled target is no longer a lower-tier plan.",
                current_time,
            )

        period_start = downgrade.effective_at
        period_end = SubscriptionService._get_billing_period_end(
            period_start,
            downgrade.target_billing_interval,
        )
        subscription.plan = target_plan
        subscription.plan_name = downgrade.target_plan_name
        # The captured amount prepays this period; renewals use the plan's
        # current price after the prepaid period ends.
        subscription.plan_price = target_plan.price
        subscription.plan_currency = (target_plan.currency or "").strip().upper()
        subscription.billing_interval = downgrade.target_billing_interval
        subscription.status = Subscription.SubscriptionStatus.ACTIVE
        subscription.start_date = period_start
        subscription.end_date = period_end
        subscription.cancel_at_period_end = False
        subscription.cancellation_requested_at = None
        subscription.active_job_limit = downgrade.target_active_job_limit
        subscription.monthly_publication_limit = (
            downgrade.target_monthly_publication_limit
        )
        subscription.monthly_ai_credit_allowance = (
            downgrade.target_monthly_ai_credit_allowance
        )
        subscription.selection_version += 1
        subscription.save(
            update_fields=[
                "plan",
                "plan_name",
                "plan_price",
                "plan_currency",
                "billing_interval",
                "status",
                "start_date",
                "end_date",
                "cancel_at_period_end",
                "cancellation_requested_at",
                "active_job_limit",
                "monthly_publication_limit",
                "monthly_ai_credit_allowance",
                "selection_version",
                "updated_at",
            ]
        )

        usage_period, _ = (
            SubscriptionRenewalService._create_usage_period(
                subscription,
                period_start,
                period_end,
            )
        )
        SubscriptionRenewalService._reset_monthly_credits(
            subscription,
            usage_period,
        )
        SubscriptionRenewal.objects.update_or_create(
            payment=payment,
            defaults={
                "subscription": subscription,
                "period_start": period_start,
                "period_end": period_end,
                "applied_at": current_time,
            },
        )

        downgrade.status = SubscriptionDowngrade.DowngradeStatus.APPLIED
        downgrade.applied_at = current_time
        SubscriptionDowngradeRepository.save_downgrade(
            downgrade,
            update_fields=["status", "applied_at", "updated_at"],
        )
        SubscriptionInvoiceService.issue_invoice(payment)
        return downgrade

    @staticmethod
    @transaction.atomic
    def schedule_captured_downgrade(downgrade_id):
        downgrade_reference = SubscriptionDowngradeRepository.get_by_id(
            downgrade_id
        )
        if downgrade_reference is None:
            return None

        Company.objects.select_for_update().get(
            pk=downgrade_reference.subscription.company_id
        )
        subscription = SubscriptionRepository.get_subscription_for_update(
            subscription_id=downgrade_reference.subscription_id,
            company_id=downgrade_reference.subscription.company_id,
        )
        downgrade = SubscriptionDowngradeRepository.get_by_id(
            downgrade_id,
            for_update=True,
        )
        if downgrade is None:
            return None
        if downgrade.status in (
            SubscriptionDowngrade.DowngradeStatus.PENDING,
            SubscriptionDowngrade.DowngradeStatus.APPLIED,
        ):
            return downgrade
        if downgrade.status != SubscriptionDowngrade.DowngradeStatus.CAPTURED:
            return downgrade

        current_time = timezone.now()
        payment = downgrade.payment
        if (
            payment is None
            or payment.status != Payment.PaymentStatus.SUCCESS
            or not payment.razorpay_payment_id
            or payment.paid_at is None
        ):
            return SubscriptionDowngradeService._mark_manual_review(
                downgrade,
                "The captured downgrade payment is missing verified payment "
                "details.",
            )
        if (
            subscription is None
            or subscription.status != Subscription.SubscriptionStatus.ACTIVE
            or subscription.end_date != downgrade.effective_at
            or subscription.selection_version
            != downgrade.source_subscription_version
            or subscription.plan_id != downgrade.source_plan_id
            or (subscription.plan_name or subscription.plan.name)
            != downgrade.source_plan_name
            or subscription.plan_price != downgrade.source_plan_price
            or (subscription.plan_currency or "").strip().upper()
            != downgrade.source_plan_currency
            or subscription.billing_interval
            != downgrade.source_billing_interval
            or subscription.cancel_at_period_end
            or subscription.cancellation_requested_at is not None
        ):
            return SubscriptionDowngradeService._mark_manual_review(
                downgrade,
                "Payment was captured, but the original subscription is no "
                "longer eligible for this scheduled downgrade. The payment "
                "was retained for support reconciliation.",
            )
        if downgrade.effective_at <= current_time:
            return SubscriptionDowngradeService._mark_manual_review(
                downgrade,
                "Payment was captured after the scheduled effective date. "
                "Support reconciliation is required.",
            )

        downgrade.status = SubscriptionDowngrade.DowngradeStatus.PENDING
        downgrade.save(update_fields=["status", "updated_at"])
        AdminSubscriptionNotificationService.downgrade_scheduled(
            subscription=subscription,
            payment=payment,
            downgrade=downgrade,
        )
        return downgrade

    @staticmethod
    def _mark_manual_review(downgrade, reason):
        downgrade.status = SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW
        downgrade.resolution_reason = reason
        SubscriptionDowngradeRepository.save_downgrade(
            downgrade,
            update_fields=[
                "status",
                "resolution_reason",
                "updated_at",
            ],
        )
        return downgrade

    @staticmethod
    def process_due_downgrades():
        processed_count = 0
        captured_ids = SubscriptionDowngradeRepository.get_captured_ids()
        for downgrade_id in captured_ids:
            downgrade = (
                SubscriptionDowngradeService.schedule_captured_downgrade(
                    downgrade_id
                )
            )
            if (
                downgrade is not None
                and downgrade.status
                == SubscriptionDowngrade.DowngradeStatus.PENDING
            ):
                processed_count += 1

        downgrade_ids = SubscriptionDowngradeRepository.get_due_ids(
            timezone.now()
        )
        for downgrade_id in downgrade_ids:
            downgrade = (
                SubscriptionDowngradeService.apply_due_downgrade(
                    downgrade_id
                )
            )
            if (
                downgrade is not None
                and downgrade.status
                != SubscriptionDowngrade.DowngradeStatus.PENDING
            ):
                processed_count += 1
        return processed_count
