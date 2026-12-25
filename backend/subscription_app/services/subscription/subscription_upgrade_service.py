from decimal import Decimal, ROUND_HALF_UP
from datetime import timedelta
import hashlib
import json
import logging
from uuid import uuid4

from django.core.exceptions import (
    PermissionDenied as DjangoPermissionDenied,
    ValidationError as DjangoValidationError,
)
from django.db import DatabaseError, InterfaceError, OperationalError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError

from company_app.models import Company
from subscription_app.models import (
    AICreditTransaction,
    AICreditWallet,
    CompanySubscriptionUsage,
    Payment,
    PaymentOrderCreationRecovery,
    Subscription,
    SubscriptionDowngrade,
    SubscriptionPlan,
    SubscriptionUpgrade,
    SubscriptionUpgradeRecovery,
)
from subscription_app.repositories.subscription.subscription_repository import (
    SubscriptionRepository,
)
from subscription_app.repositories.subscription.subscription_upgrade_repository import (
    SubscriptionUpgradeRepository,
)
from subscription_app.repositories.subscription.subscription_downgrade_repository import (
    SubscriptionDowngradeRepository,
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


PLAN_TIER_RANK = {
    SubscriptionPlan.PlanType.STARTER: 1,
    SubscriptionPlan.PlanType.GROWTH: 2,
    SubscriptionPlan.PlanType.BUSINESS: 3,
}

logger = logging.getLogger(__name__)


class SubscriptionUpgradeApplicationPending(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = (
        "Payment was captured, but the plan upgrade could not yet be applied. "
        "The captured payment is retained for reconciliation."
    )
    default_code = "subscription_upgrade_application_pending"


class SubscriptionUpgradePermanentConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = (
        "The captured payment cannot safely be applied to this upgrade."
    )
    default_code = "subscription_upgrade_permanent_conflict"


class SubscriptionUpgradeService:

    MAX_RECOVERY_ATTEMPTS = 5
    RECOVERY_LEASE_DURATION = timedelta(minutes=10)

    @staticmethod
    def _capture_recovery_key(
        payment,
        razorpay_order_id,
        razorpay_payment_id,
        captured_amount,
        captured_currency,
        captured_at,
        capture_fingerprint,
    ):
        if razorpay_payment_id:
            identity = f"razorpay-payment:{razorpay_payment_id}"
        elif capture_fingerprint:
            identity = f"capture-evidence:{capture_fingerprint}"
        else:
            identity = json.dumps(
                {
                    "payment_id": payment.pk,
                    "order_id": razorpay_order_id,
                    "amount": captured_amount,
                    "currency": captured_currency,
                    "captured_at": (
                        captured_at.isoformat()
                        if captured_at is not None
                        else None
                    ),
                },
                sort_keys=True,
                separators=(",", ":"),
            )
        return hashlib.sha256(identity.encode("utf-8")).hexdigest()

    @staticmethod
    @transaction.atomic
    def record_unmatched_captured_payment(
        payment,
        razorpay_order_id,
        razorpay_payment_id,
        captured_amount,
        captured_currency,
        reason,
        captured_at=None,
        capture_fingerprint=None,
        preserve_payment_state=False,
    ):
        if payment.payment_type not in (
            Payment.PaymentType.SUBSCRIPTION,
            Payment.PaymentType.SUBSCRIPTION_UPGRADE,
            Payment.PaymentType.SUBSCRIPTION_DOWNGRADE,
        ):
            raise ValidationError(
                "The captured payment is not a subscription payment."
            )
        razorpay_order_id = (
            razorpay_order_id.strip()
            if isinstance(razorpay_order_id, str)
            and razorpay_order_id.strip()
            else None
        )
        razorpay_payment_id = (
            razorpay_payment_id.strip()
            if isinstance(razorpay_payment_id, str)
            and razorpay_payment_id.strip()
            else None
        )
        if (
            captured_amount is not None
            and (
                isinstance(captured_amount, bool)
                or not isinstance(captured_amount, int)
                or captured_amount <= 0
            )
        ):
            raise ValidationError(
                "The provider capture amount is invalid."
            )

        expected_amount = None
        expected_currency = (payment.currency or "").strip().upper()
        try:
            expected_amount, expected_currency = (
                SubscriptionPaymentService.get_minor_amount(
                    amount=payment.amount,
                    currency=payment.currency,
                    field_name="payment",
                )
            )
        except ValidationError:
            pass

        captured_currency_normalized = (
            captured_currency.strip().upper()
            if isinstance(captured_currency, str)
            else ""
        )
        currency_is_valid = (
            len(captured_currency_normalized) == 3
            and captured_currency_normalized.isascii()
            and captured_currency_normalized.isalpha()
        )
        if not currency_is_valid:
            captured_currency_normalized = ""

        captured_at = captured_at or timezone.now()
        capture_key = SubscriptionUpgradeService._capture_recovery_key(
            payment=payment,
            razorpay_order_id=razorpay_order_id,
            razorpay_payment_id=razorpay_payment_id,
            captured_amount=captured_amount,
            captured_currency=captured_currency_normalized,
            captured_at=captured_at,
            capture_fingerprint=capture_fingerprint,
        )
        existing_recovery = (
            SubscriptionUpgradeRepository.get_recovery_by_capture_key(
                capture_key,
                for_update=True,
            )
        )
        if existing_recovery is None and razorpay_payment_id:
            existing_recovery = (
                SubscriptionUpgradeRepository
                .get_recovery_by_razorpay_payment_id(
                    razorpay_payment_id,
                    for_update=True,
                )
            )
            if (
                existing_recovery is not None
                and existing_recovery.payment_id != payment.pk
            ):
                raise ValidationError(
                    "The Razorpay payment ID is already linked to another "
                    "local payment."
                )
        if existing_recovery is not None:
            return existing_recovery

        if payment.status not in (
            Payment.PaymentStatus.PENDING,
            Payment.PaymentStatus.FAILED,
            Payment.PaymentStatus.SUCCESS,
            Payment.PaymentStatus.REFUNDED,
        ):
            raise ValidationError(
                "The payment is not in a state that can record capture."
            )
        if (
            payment.status
            in (
                Payment.PaymentStatus.PENDING,
                Payment.PaymentStatus.FAILED,
            )
            and not preserve_payment_state
        ):
            payment.status = Payment.PaymentStatus.SUCCESS
            if (
                razorpay_order_id
                and (
                    not payment.razorpay_order_id
                    or payment.razorpay_order_id == razorpay_order_id
                )
            ):
                payment.razorpay_order_id = razorpay_order_id
            if not payment.razorpay_payment_id and razorpay_payment_id:
                payment.razorpay_payment_id = razorpay_payment_id
            payment.paid_at = captured_at
            payment.failure_reason = (
                ""
                if (
                    expected_amount is not None
                    and captured_amount is not None
                    and currency_is_valid
                    and captured_amount == expected_amount
                    and captured_currency_normalized == expected_currency
                )
                else (
                    "Razorpay capture amount or currency did not match the "
                    "stored payment quote."
                )
            )
            payment.save(
                update_fields=[
                    "status",
                    "razorpay_order_id",
                    "razorpay_payment_id",
                    "paid_at",
                    "failure_reason",
                    "updated_at",
                ]
            )

        mismatch_reason = ""
        if (
            expected_amount is None
            or captured_amount is None
            or captured_amount != expected_amount
            or captured_currency_normalized != expected_currency
            or not currency_is_valid
        ):
            mismatch_reason = (
                " The captured amount or currency differs from the original "
                "stored payment amount; the payment must not be applied."
            )
        if (
            payment.razorpay_order_id
            and razorpay_order_id
            and payment.razorpay_order_id != razorpay_order_id
        ):
            mismatch_reason += (
                " The captured Razorpay order ID differs from the locally "
                "stored order ID."
            )
        if (
            payment.razorpay_payment_id
            and razorpay_payment_id
            and payment.razorpay_payment_id != razorpay_payment_id
        ):
            mismatch_reason += (
                " This is an additional captured Razorpay payment ID for "
                "a payment that already records another capture."
            )
        if payment.status == Payment.PaymentStatus.REFUNDED:
            mismatch_reason += (
                " The local payment is already REFUNDED; capture details "
                "were retained without changing its status."
            )
        if not razorpay_order_id:
            mismatch_reason += " The Razorpay order ID is missing."
        if not razorpay_payment_id:
            mismatch_reason += " The Razorpay payment ID is missing."

        recovery_reason = f"{reason}{mismatch_reason}"
        related_upgrade = SubscriptionUpgradeRepository.get_for_payment(
            payment.pk,
            for_update=True,
        )
        if related_upgrade is not None:
            SubscriptionUpgradeService.mark_manual_review(
                related_upgrade,
                recovery_reason,
            )
        if (
            payment.payment_type
            == Payment.PaymentType.SUBSCRIPTION_DOWNGRADE
        ):
            related_downgrade = (
                SubscriptionDowngradeRepository.get_for_payment(
                    payment.pk,
                    for_update=True,
                )
            )
            if (
                related_downgrade is not None
                and related_downgrade.status
                in (
                    SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING,
                    SubscriptionDowngrade.DowngradeStatus.CAPTURED,
                )
            ):
                related_downgrade.status = (
                    SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW
                )
                related_downgrade.resolution_reason = recovery_reason
                related_downgrade.save(
                    update_fields=[
                        "status",
                        "resolution_reason",
                        "updated_at",
                    ]
                )

        recovery = SubscriptionUpgradeRepository.create_recovery(
            payment=payment,
            company_id=payment.company_id,
            subscription_id=payment.subscription_id,
            razorpay_order_id=razorpay_order_id,
            razorpay_payment_id=razorpay_payment_id,
            capture_key=capture_key,
            captured_amount_minor=captured_amount,
            captured_currency=captured_currency_normalized,
            recovery_reason=recovery_reason,
        )
        return recovery

    @staticmethod
    @transaction.atomic
    def resolve_capture_recovery(
        recovery_id,
        actor,
        decision,
        resolution_reason,
    ):
        permission = "subscription_app.change_subscriptionupgraderecovery"
        if (
            not actor
            or not actor.is_authenticated
            or not actor.is_staff
            or not actor.has_perm(permission)
        ):
            raise DjangoPermissionDenied(
                "Only authorized support staff can resolve payment recovery."
            )
        if decision != "KEEP_BLOCKED":
            raise DjangoValidationError(
                "Captured-payment recovery can only be resolved while "
                "keeping checkout blocked. Checkout release requires a "
                "separate verified per-capture refund resolution."
            )
        resolution_reason = (resolution_reason or "").strip()
        if not resolution_reason:
            raise DjangoValidationError(
                "A resolution reason is required."
            )

        reference = SubscriptionUpgradeRecovery.objects.filter(
            pk=recovery_id
        ).values("company_id", "payment_id").first()
        if reference is None:
            raise DjangoValidationError("The recovery record no longer exists.")
        Company.objects.select_for_update().get(pk=reference["company_id"])
        payment = (
            Payment.objects.select_for_update()
            .filter(
                pk=reference["payment_id"],
                company_id=reference["company_id"],
            )
            .first()
        )
        recovery = (
            SubscriptionUpgradeRecovery.objects.select_for_update()
            .filter(pk=recovery_id)
            .first()
        )
        if (
            recovery is None
            or payment is None
        ):
            raise DjangoValidationError(
                "The payment recovery record is unavailable."
            )

        recovery.status = SubscriptionUpgradeRecovery.RecoveryStatus.RESOLVED
        recovery.resolution_decision = decision
        recovery.resolution_reason = resolution_reason
        recovery.resolved_by = actor
        recovery.resolved_at = timezone.now()
        recovery.save(
            update_fields=[
                "status",
                "resolution_decision",
                "resolution_reason",
                "resolved_by",
                "resolved_at",
                "updated_at",
            ]
        )
        return recovery

    @staticmethod
    def resolve_order_creation_recovery(
        recovery_id,
        actor,
        decision,
        resolution_reason,
        provider_order_id=None,
    ):
        permission = (
            "subscription_app.change_paymentordercreationrecovery"
        )
        if (
            not actor
            or not actor.is_authenticated
            or not actor.is_staff
            or not actor.has_perm(permission)
        ):
            raise DjangoPermissionDenied(
                "Only authorized support staff can resolve order attempts."
            )
        resolution_reason = (resolution_reason or "").strip()
        if not resolution_reason:
            raise DjangoValidationError(
                "A resolution reason is required."
            )
        if decision not in ("NO_ORDER_CONFIRMED", "ORDER_CONFIRMED"):
            raise DjangoValidationError(
                "The order-creation resolution decision is invalid."
            )

        reference = PaymentOrderCreationRecovery.objects.filter(
            pk=recovery_id
        ).values("company_id", "payment_id").first()
        if reference is None:
            raise DjangoValidationError(
                "The order-creation recovery record no longer exists."
            )
        payment_snapshot = Payment.objects.filter(
            pk=reference["payment_id"],
            company_id=reference["company_id"],
        ).first()
        if payment_snapshot is None:
            raise DjangoValidationError(
                "The payment order attempt no longer exists."
            )

        provider_order = None
        if decision == "ORDER_CONFIRMED":
            provider_order_id = (provider_order_id or "").strip()
            if not provider_order_id:
                raise DjangoValidationError(
                    "The verified provider order ID is required."
                )
            try:
                amount, currency = SubscriptionPaymentService.get_minor_amount(
                    amount=payment_snapshot.amount,
                    currency=payment_snapshot.currency,
                    field_name="payment",
                )
            except ValidationError as error:
                raise DjangoValidationError(
                    "The stored payment amount or currency is invalid."
                ) from error
            from company_app.services.payment.company_subscription_payment_service import (
                CompanySubscriptionPaymentService,
            )

            provider_order = (
                CompanySubscriptionPaymentService
                ._fetch_provider_order_for_support_resolution(
                    order_id=provider_order_id,
                    receipt=f"subpay-{payment_snapshot.pk}",
                    amount=amount,
                    currency=currency,
                )
            )

        with transaction.atomic():
            Company.objects.select_for_update().get(
                pk=reference["company_id"]
            )
            payment = (
                Payment.objects.select_for_update()
                .filter(
                    pk=reference["payment_id"],
                    company_id=reference["company_id"],
                )
                .first()
            )
            subscription = (
                SubscriptionRepository.get_subscription_for_update(
                    subscription_id=(
                        payment.subscription_id if payment is not None else None
                    ),
                    company_id=reference["company_id"],
                )
                if payment is not None and payment.subscription_id
                else None
            )
            recovery = (
                PaymentOrderCreationRecovery.objects.select_for_update()
                .filter(pk=recovery_id)
                .first()
            )
            if (
                payment is None
                or recovery is None
                or recovery.status
                != PaymentOrderCreationRecovery.RecoveryStatus.OPEN
            ):
                raise DjangoValidationError(
                    "Only open order-creation recovery records can be resolved."
                )
            if payment.status != Payment.PaymentStatus.PENDING:
                raise DjangoValidationError(
                    "Only pending payment order attempts can be resolved."
                )

            if decision == "NO_ORDER_CONFIRMED":
                if (
                    payment.razorpay_order_id
                    or payment.order_creation_status
                    not in (
                        Payment.OrderCreationStatus.IN_PROGRESS,
                        Payment.OrderCreationStatus.AMBIGUOUS,
                    )
                ):
                    raise DjangoValidationError(
                        "The attempt already has a stored order and cannot "
                        "be resolved as having no order."
                    )
                payment.order_creation_status = (
                    Payment.OrderCreationStatus.REJECTED
                )
                payment.order_creation_error = (
                    "Support verified that no Razorpay order exists for "
                    "this attempt. Receipt lookup is still required before "
                    "any retry."
                )
                payment.order_creation_attempt_id = None
                payment.order_creation_started_at = None
            else:
                if (
                    payment.amount != payment_snapshot.amount
                    or payment.currency != payment_snapshot.currency
                    or payment.razorpay_order_id
                    not in (None, "", provider_order_id)
                    or payment.razorpay_order_id
                    and payment.razorpay_order_id != provider_order_id
                    or provider_order.get("id") != provider_order_id
                    or Payment.objects.filter(
                        razorpay_order_id=provider_order_id
                    ).exclude(pk=payment.pk).exists()
                ):
                    raise DjangoValidationError(
                        "The payment attempt changed or the verified order "
                        "is already linked elsewhere."
                    )
                if (
                    payment.payment_type == Payment.PaymentType.SUBSCRIPTION
                    and (
                        subscription is None
                        or subscription.status
                        != Subscription.SubscriptionStatus.PENDING
                        or not CompanySubscriptionPaymentService
                        ._attempt_matches_subscription(
                            payment,
                            subscription,
                            (subscription.plan_currency or "").strip().upper(),
                        )
                    )
                ):
                    raise DjangoValidationError(
                        "The pending subscription no longer matches this "
                        "payment order."
                    )
                if (
                    payment.payment_type
                    == Payment.PaymentType.SUBSCRIPTION_UPGRADE
                ):
                    upgrade = (
                        SubscriptionUpgradeRepository.get_for_payment(
                            payment.pk,
                            for_update=True,
                        )
                    )
                    if (
                        subscription is None
                        or upgrade is None
                        or upgrade.status
                        != SubscriptionUpgrade.UpgradeStatus.PENDING
                        or not CompanySubscriptionPaymentService
                        ._attempt_matches_upgrade(payment, upgrade)
                        or not SubscriptionUpgradeService._source_matches(
                            subscription,
                            upgrade,
                        )
                    ):
                        raise DjangoValidationError(
                            "The pending upgrade quote no longer matches this "
                            "payment order."
                        )
                payment.razorpay_order_id = provider_order_id
                payment.order_creation_status = (
                    Payment.OrderCreationStatus.CREATED
                )
                payment.order_creation_error = ""

            payment.save(
                update_fields=[
                    "razorpay_order_id",
                    "order_creation_status",
                    "order_creation_error",
                    "order_creation_attempt_id",
                    "order_creation_started_at",
                    "updated_at",
                ]
            )
            recovery.status = (
                PaymentOrderCreationRecovery.RecoveryStatus.RESOLVED
            )
            recovery.resolution_decision = decision
            recovery.resolution_reason = resolution_reason
            recovery.resolved_by = actor
            recovery.resolved_at = timezone.now()
            recovery.save(
                update_fields=[
                    "status",
                    "resolution_decision",
                    "resolution_reason",
                    "resolved_by",
                    "resolved_at",
                    "updated_at",
                ]
            )
            return recovery

    @staticmethod
    def record_stale_order_creation_attempts(batch_size=50):
        cutoff = timezone.now() - SubscriptionUpgradeService.RECOVERY_LEASE_DURATION
        payment_ids = (
            SubscriptionUpgradeRepository
            .get_stale_order_creation_payment_ids(
                cutoff=cutoff,
                limit=batch_size,
            )
        )
        recorded = 0
        for payment_id in payment_ids:
            company_id = Payment.objects.filter(
                pk=payment_id
            ).values_list("company_id", flat=True).first()
            if company_id is None:
                continue
            try:
                with transaction.atomic():
                    Company.objects.select_for_update().get(pk=company_id)
                    payment = (
                        Payment.objects.select_for_update()
                        .filter(
                            pk=payment_id,
                            company_id=company_id,
                            status=Payment.PaymentStatus.PENDING,
                            order_creation_status=(
                                Payment.OrderCreationStatus.IN_PROGRESS
                            ),
                            order_creation_started_at__lte=cutoff,
                        )
                        .filter(
                            Q(razorpay_order_id__isnull=True)
                            | Q(razorpay_order_id="")
                        )
                        .first()
                    )
                    if payment is None:
                        continue
                    payment.order_creation_status = (
                        Payment.OrderCreationStatus.AMBIGUOUS
                    )
                    payment.order_creation_error = (
                        "The order-creation attempt exceeded its recovery "
                        "lease. The outcome is ambiguous; no new order was "
                        "created."
                    )
                    payment.save(
                        update_fields=[
                            "order_creation_status",
                            "order_creation_error",
                            "updated_at",
                        ]
                    )
                    PaymentOrderCreationRecovery.objects.get_or_create(
                        payment=payment,
                        status=PaymentOrderCreationRecovery
                        .RecoveryStatus.OPEN,
                        defaults={
                            "company_id": payment.company_id,
                            "attempt_id": payment.order_creation_attempt_id,
                            "recovery_reason": (
                                "Order creation was in progress beyond the "
                                "recovery lease. The provider outcome could "
                                "not be confirmed locally; investigate the "
                                "receipt with support before another order "
                                "is created."
                            ),
                        },
                    )
                    recorded += 1
            except DatabaseError:
                logger.exception(
                    "Could not record stale order attempt for payment %s.",
                    payment_id,
                )
        return recorded

    @staticmethod
    def _claim_recovery_attempt(upgrade_id):
        with transaction.atomic():
            upgrade_reference = SubscriptionUpgradeRepository.get_by_id(
                upgrade_id
            )
            if upgrade_reference is None:
                return None, None
            Company.objects.select_for_update().get(
                pk=upgrade_reference.subscription.company_id
            )
            SubscriptionRepository.get_subscription_for_update(
                subscription_id=upgrade_reference.subscription_id,
                company_id=upgrade_reference.subscription.company_id,
            )
            upgrade = SubscriptionUpgradeRepository.get_by_id(
                upgrade_id,
                for_update=True,
            )
            if upgrade is None:
                return None, None
            if upgrade.status in (
                SubscriptionUpgrade.UpgradeStatus.APPLIED,
                SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW,
            ):
                return upgrade, None
            if upgrade.status != SubscriptionUpgrade.UpgradeStatus.CAPTURED:
                return upgrade, None

            now = timezone.now()
            if (
                upgrade.next_recovery_attempt_at is not None
                and upgrade.next_recovery_attempt_at > now
            ):
                return upgrade, None
            if (
                upgrade.recovery_lease_expires_at is not None
                and upgrade.recovery_lease_expires_at > now
            ):
                return upgrade, None
            if (
                upgrade.recovery_attempt_count
                >= SubscriptionUpgradeService.MAX_RECOVERY_ATTEMPTS
            ):
                return (
                    SubscriptionUpgradeService.mark_manual_review(
                        upgrade,
                        "Automatic recovery attempt limit reached; "
                        "support review is required.",
                    ),
                    None,
                )

            token = uuid4()
            upgrade.recovery_attempt_count += 1
            upgrade.last_recovery_attempt_at = now
            upgrade.next_recovery_attempt_at = None
            upgrade.recovery_lease_token = token
            upgrade.recovery_lease_expires_at = (
                now + SubscriptionUpgradeService.RECOVERY_LEASE_DURATION
            )
            upgrade.recovery_reason = (
                f"Automatic recovery attempt "
                f"{upgrade.recovery_attempt_count} of "
                f"{SubscriptionUpgradeService.MAX_RECOVERY_ATTEMPTS}."
            )
            SubscriptionUpgradeRepository.save_upgrade(
                upgrade,
                update_fields=[
                    "recovery_attempt_count",
                    "last_recovery_attempt_at",
                    "next_recovery_attempt_at",
                    "recovery_lease_token",
                    "recovery_lease_expires_at",
                    "recovery_reason",
                    "updated_at",
                ],
            )
            return upgrade, token

    @staticmethod
    def _record_recovery_claim_failure(upgrade_id, error):
        with transaction.atomic():
            upgrade_reference = SubscriptionUpgradeRepository.get_by_id(
                upgrade_id
            )
            if upgrade_reference is None:
                return None
            Company.objects.select_for_update().get(
                pk=upgrade_reference.subscription.company_id
            )
            SubscriptionRepository.get_subscription_for_update(
                subscription_id=upgrade_reference.subscription_id,
                company_id=upgrade_reference.subscription.company_id,
            )
            upgrade = SubscriptionUpgradeRepository.get_by_id(
                upgrade_id,
                for_update=True,
            )
            if (
                upgrade is None
                or upgrade.status
                != SubscriptionUpgrade.UpgradeStatus.CAPTURED
            ):
                return upgrade

            now = timezone.now()
            if (
                upgrade.next_recovery_attempt_at is not None
                and upgrade.next_recovery_attempt_at > now
            ):
                return upgrade
            if (
                upgrade.recovery_lease_expires_at is not None
                and upgrade.recovery_lease_expires_at > now
            ):
                return upgrade

            if (
                upgrade.recovery_attempt_count
                >= SubscriptionUpgradeService.MAX_RECOVERY_ATTEMPTS
            ):
                upgrade.status = (
                    SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW
                )
                upgrade.recovery_reason = (
                    "Automatic recovery attempt limit reached while "
                    "claiming the upgrade; support review is required."
                )
                upgrade.next_recovery_attempt_at = None
            else:
                upgrade.recovery_attempt_count += 1
                upgrade.last_recovery_attempt_at = now
                is_transient = isinstance(
                    error,
                    (OperationalError, InterfaceError),
                )
                upgrade.recovery_reason = (
                    "Recovery claim failed "
                    f"({type(error).__name__}): {str(error)[:400]}"
                )
                if (
                    not is_transient
                    or upgrade.recovery_attempt_count
                    >= SubscriptionUpgradeService.MAX_RECOVERY_ATTEMPTS
                ):
                    upgrade.status = (
                        SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW
                    )
                    upgrade.next_recovery_attempt_at = None
                    upgrade.recovery_reason = (
                        f"{upgrade.recovery_reason} Support review is required."
                    )
                else:
                    delay_minutes = min(
                        2 ** max(upgrade.recovery_attempt_count - 1, 0),
                        30,
                    )
                    upgrade.next_recovery_attempt_at = (
                        now + timedelta(minutes=delay_minutes)
                    )

            upgrade.recovery_lease_token = None
            upgrade.recovery_lease_expires_at = None
            SubscriptionUpgradeRepository.save_upgrade(
                upgrade,
                update_fields=[
                    "status",
                    "recovery_attempt_count",
                    "last_recovery_attempt_at",
                    "next_recovery_attempt_at",
                    "recovery_lease_token",
                    "recovery_lease_expires_at",
                    "recovery_reason",
                    "updated_at",
                ],
            )
            return upgrade

    @staticmethod
    def _record_temporary_failure(upgrade_id, lease_token, error):
        with transaction.atomic():
            upgrade = SubscriptionUpgradeRepository.get_by_id(
                upgrade_id,
                for_update=True,
            )
            if upgrade is None:
                return None, False
            if upgrade.status != SubscriptionUpgrade.UpgradeStatus.CAPTURED:
                return upgrade, (
                    upgrade.status
                    in (
                        SubscriptionUpgrade.UpgradeStatus.APPLIED,
                        SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW,
                    )
                )
            if upgrade.recovery_lease_token != lease_token:
                return upgrade, False

            now = timezone.now()
            upgrade.recovery_reason = (
                "Temporary application failure "
                f"({type(error).__name__}): {str(error)[:400]}"
            )
            if (
                upgrade.recovery_attempt_count
                >= SubscriptionUpgradeService.MAX_RECOVERY_ATTEMPTS
            ):
                upgrade.status = (
                    SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW
                )
                upgrade.next_recovery_attempt_at = None
                upgrade.recovery_reason = (
                    f"{upgrade.recovery_reason} Automatic retry limit "
                    "reached; support review is required."
                )
            else:
                delay_minutes = min(
                    2 ** max(upgrade.recovery_attempt_count - 1, 0),
                    30,
                )
                upgrade.next_recovery_attempt_at = (
                    now + timedelta(minutes=delay_minutes)
                )
            upgrade.recovery_lease_token = None
            upgrade.recovery_lease_expires_at = None
            SubscriptionUpgradeRepository.save_upgrade(
                upgrade,
                update_fields=[
                    "status",
                    "next_recovery_attempt_at",
                    "recovery_lease_token",
                    "recovery_lease_expires_at",
                    "recovery_reason",
                    "updated_at",
                ],
            )
            return upgrade, (
                upgrade.status == SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW
            )

    @staticmethod
    def _record_permanent_failure(upgrade_id, lease_token, error):
        logger.exception(
            "Unexpected permanent failure applying captured subscription "
            "upgrade %s.",
            upgrade_id,
        )
        with transaction.atomic():
            upgrade = SubscriptionUpgradeRepository.get_by_id(
                upgrade_id,
                for_update=True,
            )
            if upgrade is None:
                return None
            if upgrade.status in (
                SubscriptionUpgrade.UpgradeStatus.APPLIED,
                SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW,
            ):
                return upgrade
            if upgrade.recovery_lease_token != lease_token:
                return upgrade
            return SubscriptionUpgradeService.mark_manual_review(
                upgrade,
                "An unsafe or permanent error prevented applying the "
                f"captured upgrade ({type(error).__name__}). Support review "
                "is required; the captured payment was retained.",
            )

    @staticmethod
    def record_captured_payments_needing_recovery(batch_size=50):
        payment_ids = (
            SubscriptionUpgradeRepository
            .get_captured_payment_ids_needing_recovery(limit=batch_size)
        )
        recorded = 0
        for payment_id in payment_ids:
            company_id = Payment.objects.filter(
                pk=payment_id
            ).values_list("company_id", flat=True).first()
            if company_id is None:
                continue
            try:
                with transaction.atomic():
                    Company.objects.select_for_update().get(pk=company_id)
                    payment = (
                        Payment.objects.select_for_update()
                        .filter(
                            pk=payment_id,
                            payment_type=Payment.PaymentType.SUBSCRIPTION_UPGRADE,
                            status=Payment.PaymentStatus.SUCCESS,
                            upgrade_recoveries__isnull=True,
                        )
                        .filter(
                            Q(subscription_upgrade__isnull=True)
                            | Q(razorpay_order_id__isnull=True)
                            | Q(razorpay_order_id="")
                            | Q(razorpay_payment_id__isnull=True)
                            | Q(razorpay_payment_id="")
                        )
                        .first()
                    )
                    if payment is None:
                        continue
                    upgrade = (
                        SubscriptionUpgradeRepository.get_for_payment(
                            payment.pk
                        )
                    )
                    missing_identifiers = []
                    if not payment.razorpay_order_id:
                        missing_identifiers.append("Razorpay order ID")
                    if not payment.razorpay_payment_id:
                        missing_identifiers.append("Razorpay payment ID")
                    if upgrade is None:
                        reason = (
                            "A locally successful upgrade payment has no "
                            "linked SubscriptionUpgrade quote record."
                        )
                    else:
                        reason = (
                            "A locally successful upgrade payment has a "
                            "linked quote but incomplete provider capture "
                            "identity."
                        )
                    if missing_identifiers:
                        reason += (
                            " Missing or blank identifiers: "
                            + ", ".join(missing_identifiers)
                            + "."
                        )
                    reason += (
                        " The provider capture amount and currency are not "
                        "available from this row. No upgrade will be applied "
                        "without the original order and pricing evidence."
                    )
                    SubscriptionUpgradeService.record_unmatched_captured_payment(
                        payment=payment,
                        razorpay_order_id=payment.razorpay_order_id,
                        razorpay_payment_id=payment.razorpay_payment_id,
                        captured_amount=None,
                        captured_currency="",
                        reason=reason,
                        captured_at=payment.paid_at,
                    )
                    recorded += 1
            except DatabaseError:
                logger.exception(
                    "Could not persist recovery for captured upgrade payment %s.",
                    payment_id,
                )
        return recorded

    @staticmethod
    def retry_captured_upgrades(batch_size=50):
        orphaned_payments = (
            SubscriptionUpgradeService.record_captured_payments_needing_recovery(
                batch_size=batch_size
            )
        )
        stale_order_attempts = (
            SubscriptionUpgradeService.record_stale_order_creation_attempts(
                batch_size=batch_size
            )
        )
        now = timezone.now()
        upgrade_ids = SubscriptionUpgradeRepository.get_retryable_captured_ids(
            now=now,
            limit=batch_size,
            max_attempts=SubscriptionUpgradeService.MAX_RECOVERY_ATTEMPTS,
        )
        processed = 0
        for upgrade_id in upgrade_ids:
            try:
                SubscriptionUpgradeService.apply_captured_upgrade(upgrade_id)
            except SubscriptionUpgradeApplicationPending:
                continue
            except DatabaseError:
                logger.exception(
                    "Could not retry captured subscription upgrade %s.",
                    upgrade_id,
                )
                continue
            processed += 1
        return {
            "orphaned_payments_recorded": orphaned_payments,
            "stale_order_attempts_recorded": stale_order_attempts,
            "selected": len(upgrade_ids),
            "processed": processed,
        }

    @staticmethod
    def _timedelta_microseconds(value):
        return (
            (value.days * 86400 + value.seconds) * 1000000
            + value.microseconds
        )

    @staticmethod
    def build_quote(subscription, target_plan, quoted_at):
        if target_plan.is_active is not True:
            raise ValidationError("The selected plan is not available.")
        if target_plan.billing_interval not in (
            SubscriptionPlan.BillingInterval.MONTHLY,
            SubscriptionPlan.BillingInterval.YEARLY,
        ):
            raise ValidationError(
                "The selected plan has an invalid billing interval."
            )

        source_name = subscription.plan_name or subscription.plan.name
        source_rank = PLAN_TIER_RANK.get(source_name)
        target_rank = PLAN_TIER_RANK.get(target_plan.name)
        if source_rank is None or target_rank is None:
            raise ValidationError(
                "The current or selected plan has no configured tier."
            )
        if target_rank <= source_rank:
            raise ValidationError(
                "Choose a plan that is higher than your current plan."
            )

        if (
            subscription.status != Subscription.SubscriptionStatus.ACTIVE
            or subscription.start_date is None
            or subscription.end_date is None
            or subscription.plan_price is None
            or not subscription.billing_interval
        ):
            raise ValidationError(
                "An active subscription with a valid billing period is "
                "required to upgrade."
            )
        if not (
            subscription.start_date <= quoted_at < subscription.end_date
        ):
            raise ValidationError(
                "The current subscription is not within its billing period."
            )

        source_currency = (
            subscription.plan_currency or ""
        ).strip().upper()
        target_currency = (target_plan.currency or "").strip().upper()
        if not source_currency or source_currency != target_currency:
            raise ValidationError(
                "The current and selected plans must use the same currency."
            )

        period_microseconds = SubscriptionUpgradeService._timedelta_microseconds(
            subscription.end_date - subscription.start_date
        )
        remaining_microseconds = SubscriptionUpgradeService._timedelta_microseconds(
            subscription.end_date - quoted_at
        )
        if period_microseconds <= 0 or remaining_microseconds <= 0:
            raise ValidationError(
                "The current subscription billing period is invalid."
            )

        unused_value = (
            Decimal(subscription.plan_price)
            * Decimal(remaining_microseconds)
            / Decimal(period_microseconds)
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        upgrade_amount = (
            Decimal(target_plan.price) - unused_value
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if upgrade_amount <= 0:
            raise ValidationError(
                "The calculated upgrade payment must be greater than zero."
            )

        SubscriptionPaymentService.get_minor_amount(
            amount=upgrade_amount,
            currency=target_currency,
            field_name="upgrade_amount",
        )

        return {
            "subscription": subscription,
            "source_plan": subscription.plan,
            "target_plan": target_plan,
            "source_subscription_version": subscription.selection_version,
            "source_plan_name": source_name,
            "source_plan_price": subscription.plan_price,
            "source_plan_currency": source_currency,
            "source_billing_interval": subscription.billing_interval,
            "source_start_date": subscription.start_date,
            "source_end_date": subscription.end_date,
            "target_plan_name": target_plan.name,
            "target_plan_price": target_plan.price,
            "target_plan_currency": target_currency,
            "target_billing_interval": target_plan.billing_interval,
            "target_active_job_limit": target_plan.active_job_limit,
            "target_monthly_publication_limit": (
                target_plan.monthly_publication_limit
            ),
            "target_monthly_ai_credit_allowance": (
                target_plan.monthly_ai_credit_allowance
            ),
            "unused_value_credit": unused_value,
            "upgrade_amount": upgrade_amount,
            "quoted_at": quoted_at,
        }

    @staticmethod
    def create_attempt(payment, quote):
        values = {
            key: value
            for key, value in quote.items()
            if key not in {"subscription", "source_plan", "target_plan"}
        }
        values.update(
            subscription=quote["subscription"],
            source_plan=quote["source_plan"],
            target_plan=quote["target_plan"],
            payment=payment,
        )
        return SubscriptionUpgradeRepository.create_upgrade(**values)

    @staticmethod
    def quote_payload(upgrade):
        return {
            "id": upgrade.pk,
            "status": upgrade.status,
            "subscription_id": upgrade.subscription_id,
            "source_plan": {
                "name": upgrade.source_plan_name,
                "price": upgrade.source_plan_price,
                "currency": upgrade.source_plan_currency,
                "billing_interval": upgrade.source_billing_interval,
            },
            "target_plan": {
                "id": upgrade.target_plan_id,
                "name": upgrade.target_plan_name,
                "price": upgrade.target_plan_price,
                "currency": upgrade.target_plan_currency,
                "billing_interval": upgrade.target_billing_interval,
                "active_job_limit": upgrade.target_active_job_limit,
                "monthly_publication_limit": (
                    upgrade.target_monthly_publication_limit
                ),
                "monthly_ai_credit_allowance": (
                    upgrade.target_monthly_ai_credit_allowance
                ),
            },
            "unused_value_credit": upgrade.unused_value_credit,
            "upgrade_amount": upgrade.upgrade_amount,
            "currency": upgrade.target_plan_currency,
            "quoted_at": upgrade.quoted_at,
        }

    @staticmethod
    def _source_matches(subscription, upgrade):
        return (
            subscription.status == Subscription.SubscriptionStatus.ACTIVE
            and subscription.selection_version
            == upgrade.source_subscription_version
            and subscription.plan_id == upgrade.source_plan_id
            and (subscription.plan_name or subscription.plan.name)
            == upgrade.source_plan_name
            and subscription.plan_price == upgrade.source_plan_price
            and (subscription.plan_currency or "").strip().upper()
            == upgrade.source_plan_currency
            and subscription.billing_interval
            == upgrade.source_billing_interval
            and subscription.start_date == upgrade.source_start_date
            and subscription.end_date == upgrade.source_end_date
        )

    @staticmethod
    def mark_manual_review(upgrade, reason):
        if upgrade.status in (
            SubscriptionUpgrade.UpgradeStatus.APPLIED,
            SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW,
        ):
            return upgrade
        upgrade.status = SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW
        upgrade.recovery_reason = reason
        upgrade.next_recovery_attempt_at = None
        upgrade.recovery_lease_token = None
        upgrade.recovery_lease_expires_at = None
        SubscriptionUpgradeRepository.save_upgrade(
            upgrade,
            update_fields=[
                "status",
                "recovery_reason",
                "next_recovery_attempt_at",
                "recovery_lease_token",
                "recovery_lease_expires_at",
                "updated_at",
            ],
        )
        return upgrade

    @staticmethod
    @transaction.atomic
    def _issue_invoice_for_applied_upgrade(upgrade_id):
        upgrade_reference = SubscriptionUpgradeRepository.get_by_id(
            upgrade_id
        )
        if upgrade_reference is None:
            raise SubscriptionUpgradeApplicationPending(
                "The applied upgrade record could not be found."
            )

        Company.objects.select_for_update().get(
            pk=upgrade_reference.subscription.company_id
        )
        SubscriptionRepository.get_subscription_for_update(
            subscription_id=upgrade_reference.subscription_id,
            company_id=upgrade_reference.subscription.company_id,
        )
        upgrade = SubscriptionUpgradeRepository.get_by_id(
            upgrade_id,
            for_update=True,
        )
        if upgrade is None:
            raise SubscriptionUpgradeApplicationPending(
                "The applied upgrade record could not be found."
            )
        if upgrade.status == SubscriptionUpgrade.UpgradeStatus.APPLIED:
            payment = Payment.objects.select_for_update().get(
                pk=upgrade.payment_id
            )
            SubscriptionInvoiceService.issue_invoice(payment)
        return upgrade

    @staticmethod
    def apply_captured_upgrade(upgrade_id):
        try:
            upgrade, lease_token = (
                SubscriptionUpgradeService._claim_recovery_attempt(
                    upgrade_id
                )
            )
        except DatabaseError as error:
            logger.exception(
                "Could not claim captured subscription upgrade %s.",
                upgrade_id,
            )
            upgrade = (
                SubscriptionUpgradeService._record_recovery_claim_failure(
                    upgrade_id,
                    error,
                )
            )
            if (
                upgrade is not None
                and upgrade.status
                == SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW
            ):
                return upgrade
            raise SubscriptionUpgradeApplicationPending() from error
        if upgrade is None:
            raise SubscriptionUpgradeApplicationPending(
                "The captured upgrade could not be claimed for recovery."
            )
        if lease_token is None:
            if upgrade.status in (
                SubscriptionUpgrade.UpgradeStatus.APPLIED,
                SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW,
            ):
                if upgrade.status == SubscriptionUpgrade.UpgradeStatus.APPLIED:
                    return (
                        SubscriptionUpgradeService
                        ._issue_invoice_for_applied_upgrade(upgrade_id)
                    )
                return upgrade
            raise SubscriptionUpgradeApplicationPending()

        try:
            upgrade, pending_error = (
                SubscriptionUpgradeService
                ._apply_captured_upgrade_with_retry_lock(
                    upgrade_id,
                    lease_token,
                )
            )
        except (OperationalError, InterfaceError) as error:
            upgrade, manual_review = (
                SubscriptionUpgradeService._record_temporary_failure(
                    upgrade_id,
                    lease_token,
                    error,
                )
            )
            if manual_review:
                if (
                    upgrade is not None
                    and upgrade.status
                    == SubscriptionUpgrade.UpgradeStatus.APPLIED
                ):
                    raise
                return upgrade
            raise SubscriptionUpgradeApplicationPending() from error
        except SubscriptionUpgradePermanentConflict as error:
            upgrade = SubscriptionUpgradeService._record_permanent_failure(
                upgrade_id,
                lease_token,
                error,
            )
            if upgrade is None:
                raise
            return upgrade
        except DatabaseError as error:
            upgrade = SubscriptionUpgradeService._record_permanent_failure(
                upgrade_id,
                lease_token,
                error,
            )
            if upgrade is None:
                raise
            if upgrade.status == SubscriptionUpgrade.UpgradeStatus.APPLIED:
                raise
            return upgrade
        except Exception as error:
            upgrade = SubscriptionUpgradeService._record_permanent_failure(
                upgrade_id,
                lease_token,
                error,
            )
            if upgrade is None:
                raise
            if upgrade.status == SubscriptionUpgrade.UpgradeStatus.APPLIED:
                raise
            return upgrade

        if pending_error is not None:
            raise SubscriptionUpgradeApplicationPending() from pending_error
        return upgrade

    @staticmethod
    @transaction.atomic
    def _apply_captured_upgrade_with_retry_lock(upgrade_id, lease_token):
        upgrade_reference = SubscriptionUpgradeRepository.get_by_id(
            upgrade_id
        )
        if upgrade_reference is None:
            return None, SubscriptionUpgradeApplicationPending(
                "The captured upgrade record could not be found."
            )

        Company.objects.select_for_update().get(
            pk=upgrade_reference.subscription.company_id
        )
        SubscriptionRepository.get_subscription_for_update(
            subscription_id=upgrade_reference.subscription_id,
            company_id=upgrade_reference.subscription.company_id,
        )
        upgrade = SubscriptionUpgradeRepository.get_by_id(
            upgrade_id,
            for_update=True,
        )
        if upgrade is None:
            return None, SubscriptionUpgradeApplicationPending(
                "The captured upgrade record could not be found."
            )
        if upgrade.status in (
            SubscriptionUpgrade.UpgradeStatus.APPLIED,
            SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW,
        ):
            if upgrade.status == SubscriptionUpgrade.UpgradeStatus.APPLIED:
                payment = Payment.objects.select_for_update().get(
                    pk=upgrade.payment_id
                )
                SubscriptionInvoiceService.issue_invoice(payment)
            return upgrade, None
        if upgrade.status != SubscriptionUpgrade.UpgradeStatus.CAPTURED:
            return upgrade, SubscriptionUpgradeApplicationPending()
        if upgrade.recovery_attempt_count > (
            SubscriptionUpgradeService.MAX_RECOVERY_ATTEMPTS
        ):
            upgrade = SubscriptionUpgradeService.mark_manual_review(
                upgrade,
                "Automatic recovery attempt limit was exceeded; support "
                "review is required.",
            )
            return upgrade, None
        if (
            upgrade.recovery_lease_token != lease_token
            or upgrade.recovery_lease_expires_at is None
            or upgrade.recovery_lease_expires_at <= timezone.now()
        ):
            return upgrade, SubscriptionUpgradeApplicationPending(
                "The captured-upgrade recovery claim expired."
            )

        try:
            with transaction.atomic():
                upgrade = (
                    SubscriptionUpgradeService
                    ._apply_captured_upgrade_atomic(upgrade_id)
                )
            return upgrade, None
        except (
            OperationalError,
            InterfaceError,
            SubscriptionUpgradeApplicationPending,
        ) as error:
            upgrade, manual_review = (
                SubscriptionUpgradeService._record_temporary_failure(
                    upgrade_id,
                    lease_token,
                    error,
                )
            )
            if manual_review:
                return upgrade, None
            return upgrade, error
        except SubscriptionUpgradePermanentConflict as error:
            upgrade = SubscriptionUpgradeService._record_permanent_failure(
                upgrade_id,
                lease_token,
                error,
            )
            if upgrade is None:
                raise
            return upgrade, None
        except DatabaseError as error:
            upgrade = SubscriptionUpgradeService._record_permanent_failure(
                upgrade_id,
                lease_token,
                error,
            )
            if upgrade is None:
                raise
            return upgrade, None
        except Exception as error:
            upgrade = SubscriptionUpgradeService._record_permanent_failure(
                upgrade_id,
                lease_token,
                error,
            )
            if upgrade is None:
                raise
            return upgrade, None

    @staticmethod
    @transaction.atomic
    def _apply_captured_upgrade_atomic(upgrade_id):
        upgrade_reference = SubscriptionUpgradeRepository.get_by_id(upgrade_id)
        if upgrade_reference is None:
            raise SubscriptionUpgradeApplicationPending(
                "The captured upgrade record could not be found."
            )

        Company.objects.select_for_update().get(
            pk=upgrade_reference.subscription.company_id
        )
        subscription = SubscriptionRepository.get_subscription_for_update(
            subscription_id=upgrade_reference.subscription_id,
            company_id=upgrade_reference.subscription.company_id,
        )
        upgrade = SubscriptionUpgradeRepository.get_by_id(
            upgrade_id,
            for_update=True,
        )
        if upgrade is None:
            raise SubscriptionUpgradeApplicationPending(
                "The captured upgrade record could not be found."
            )
        payment = Payment.objects.select_for_update().get(
            pk=upgrade.payment_id
        )

        if upgrade.status == SubscriptionUpgrade.UpgradeStatus.APPLIED:
            SubscriptionInvoiceService.issue_invoice(payment)
            return upgrade
        if upgrade.status == SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW:
            return upgrade
        if upgrade.status != SubscriptionUpgrade.UpgradeStatus.CAPTURED:
            raise SubscriptionUpgradePermanentConflict(
                "The upgrade is not in the captured state."
            )
        if payment.status != Payment.PaymentStatus.SUCCESS:
            raise SubscriptionUpgradePermanentConflict(
                "The local payment record does not confirm capture."
            )
        if (
            payment.payment_type
            != Payment.PaymentType.SUBSCRIPTION_UPGRADE
            or payment.subscription_id != upgrade.subscription_id
            or payment.razorpay_payment_id is None
        ):
            return SubscriptionUpgradeService.mark_manual_review(
                upgrade,
                "The payment is marked captured, but its stored payment "
                "details do not match this upgrade. Support must investigate "
                "and decide whether to grant the upgrade or pursue a refund.",
            )

        if subscription is None:
            return SubscriptionUpgradeService.mark_manual_review(
                upgrade,
                "The captured payment is recorded, but the source "
                "subscription is unavailable. Support must decide whether "
                "to grant an equivalent upgrade or pursue a refund.",
            )

        activated_at = timezone.now()
        if subscription.end_date is None:
            return SubscriptionUpgradeService.mark_manual_review(
                upgrade,
                "The captured payment is recorded, but the source "
                "subscription has no expiry date. Support must decide "
                "whether to grant an equivalent upgrade or pursue a refund.",
            )
        if subscription.status != Subscription.SubscriptionStatus.ACTIVE:
            return SubscriptionUpgradeService.mark_manual_review(
                upgrade,
                f"The captured payment is recorded, but the source "
                f"subscription is {subscription.status}. Support must "
                "decide whether the upgrade can be granted or a refund "
                "should be pursued.",
            )
        if subscription.end_date <= activated_at:
            return SubscriptionUpgradeService.mark_manual_review(
                upgrade,
                "The captured payment is recorded, but the source "
                "subscription expired before application. Support must "
                "decide whether the upgrade can be granted or a refund "
                "should be pursued.",
            )
        if not SubscriptionUpgradeService._source_matches(
            subscription,
            upgrade,
        ):
            return SubscriptionUpgradeService.mark_manual_review(
                upgrade,
                "The captured payment is recorded, but the source "
                "subscription no longer matches the quoted plan, price, "
                "billing period, or version. Support must decide whether "
                "to grant an equivalent upgrade or pursue a refund.",
            )

        try:
            new_end_date = SubscriptionService._get_billing_period_end(
                start_date=activated_at,
                billing_interval=upgrade.target_billing_interval,
            )
        except DjangoValidationError:
            return SubscriptionUpgradeService.mark_manual_review(
                upgrade,
                "The captured payment is recorded, but the target billing "
                "period is invalid. Support must decide whether to correct "
                "the plan configuration and apply the upgrade or pursue a "
                "refund.",
            )

        subscription.plan = upgrade.target_plan
        subscription.plan_name = upgrade.target_plan_name
        subscription.plan_price = upgrade.target_plan_price
        subscription.plan_currency = upgrade.target_plan_currency
        subscription.billing_interval = upgrade.target_billing_interval
        subscription.active_job_limit = upgrade.target_active_job_limit
        subscription.monthly_publication_limit = (
            upgrade.target_monthly_publication_limit
        )
        subscription.monthly_ai_credit_allowance = (
            upgrade.target_monthly_ai_credit_allowance
        )
        subscription.start_date = activated_at
        subscription.end_date = new_end_date
        subscription.expiry_reminder_7d_sent_at = None
        subscription.expiry_reminder_3d_sent_at = None
        subscription.expiry_reminder_1d_sent_at = None
        subscription.expired_notification_sent_at = None
        subscription.selection_version += 1
        subscription.save(
            update_fields=[
                "plan",
                "plan_name",
                "plan_price",
                "plan_currency",
                "billing_interval",
                "active_job_limit",
                "monthly_publication_limit",
                "monthly_ai_credit_allowance",
                "start_date",
                "end_date",
                "expiry_reminder_7d_sent_at",
                "expiry_reminder_3d_sent_at",
                "expiry_reminder_1d_sent_at",
                "expired_notification_sent_at",
                "selection_version",
                "updated_at",
            ]
        )

        wallet = (
            AICreditWallet.objects
            .select_for_update()
            .filter(company_id=subscription.company_id)
            .first()
        )
        if wallet is None:
            wallet = AICreditWallet.objects.create(
                company_id=subscription.company_id,
            )

        old_monthly_credits = wallet.monthly_credits_remaining
        if old_monthly_credits > 0:
            AICreditTransaction.objects.create(
                company_id=subscription.company_id,
                transaction_type=AICreditTransaction.TransactionType.DEBIT,
                credit_source=AICreditTransaction.CreditSource.MONTHLY,
                amount=old_monthly_credits,
                description="Unused monthly plan credits removed by upgrade.",
                subscription=subscription,
                payment=payment,
                idempotency_key=(
                    f"subscription-upgrade-{payment.pk}-monthly-debit"
                ),
            )

        new_monthly_credits = upgrade.target_monthly_ai_credit_allowance
        wallet.monthly_credits_remaining = new_monthly_credits
        wallet.save(
            update_fields=["monthly_credits_remaining", "updated_at"]
        )
        if new_monthly_credits > 0:
            AICreditTransaction.objects.create(
                company_id=subscription.company_id,
                transaction_type=AICreditTransaction.TransactionType.CREDIT,
                credit_source=AICreditTransaction.CreditSource.MONTHLY,
                amount=new_monthly_credits,
                description=(
                    f"Monthly AI credits allocated for "
                    f"{upgrade.target_plan_name} plan upgrade."
                ),
                subscription=subscription,
                payment=payment,
                idempotency_key=(
                    f"subscription-upgrade-{payment.pk}-monthly-credit"
                ),
            )

        CompanySubscriptionUsage.objects.get_or_create(
            subscription=subscription,
            period_start=activated_at,
            period_end=new_end_date,
            defaults={
                "company_id": subscription.company_id,
                "jobs_published": 0,
                "ai_credits_used": 0,
            },
        )

        upgrade.status = SubscriptionUpgrade.UpgradeStatus.APPLIED
        upgrade.recovery_reason = ""
        upgrade.applied_at = activated_at
        upgrade.next_recovery_attempt_at = None
        upgrade.recovery_lease_token = None
        upgrade.recovery_lease_expires_at = None
        SubscriptionUpgradeRepository.save_upgrade(
            upgrade,
            update_fields=[
                "status",
                "recovery_reason",
                "applied_at",
                "next_recovery_attempt_at",
                "recovery_lease_token",
                "recovery_lease_expires_at",
                "updated_at",
            ],
        )
        SubscriptionInvoiceService.issue_invoice(payment)
        AdminSubscriptionNotificationService.upgraded(
            subscription=subscription,
            payment=payment,
            upgrade=upgrade,
        )
        return upgrade
