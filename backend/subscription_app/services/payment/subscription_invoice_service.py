from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied

from company_app.models import Company
from subscription_app.models import (
    Payment,
    Subscription,
    SubscriptionDowngrade,
    SubscriptionPlan,
    SubscriptionUpgrade,
    SubscriptionUpgradeRecovery,
)
from subscription_app.repositories.payment.subscription_invoice_repository import (
    SubscriptionInvoiceRepository,
)
from subscription_app.repositories.subscription.subscription_downgrade_repository import (
    SubscriptionDowngradeRepository,
)
from subscription_app.repositories.subscription.subscription_renewal_repository import (
    SubscriptionRenewalRepository,
)
from subscription_app.repositories.subscription.subscription_upgrade_repository import (
    SubscriptionUpgradeRepository,
)
from subscription_app.services.payment.subscription_invoice_number_service import (
    SubscriptionInvoiceNumberService,
)


class SubscriptionInvoiceIssuanceError(ValueError):
    pass


class SubscriptionInvoiceService:
    ALLOWED_PAYMENT_TYPES = (
        Payment.PaymentType.SUBSCRIPTION,
        Payment.PaymentType.SUBSCRIPTION_UPGRADE,
        Payment.PaymentType.SUBSCRIPTION_DOWNGRADE,
    )

    @staticmethod
    def get_invoice_for_download(user, payment_id):
        if (
            user is None
            or not getattr(user, "is_authenticated", False)
            or getattr(user, "role", None) != "COMPANY"
            or not getattr(user, "pk", None)
        ):
            raise PermissionDenied(
                "Only authenticated company users can download invoices."
            )

        invoice = SubscriptionInvoiceRepository.get_invoice_for_company_user(
            payment_id=payment_id,
            user_id=user.pk,
        )
        if invoice is None:
            raise NotFound("The invoice is not available.")

        if not SubscriptionInvoiceService.is_invoice_available(
            invoice.payment,
            company_id=invoice.company_id,
        ):
            raise NotFound("The invoice is not available.")
        return invoice

    @staticmethod
    def get_invoice_for_admin(user, payment_id):
        if (
            user is None
            or not getattr(user, "is_authenticated", False)
            or getattr(user, "role", None) != "ADMIN"
            or not getattr(user, "pk", None)
        ):
            raise PermissionDenied(
                "Only authenticated admins can download invoices."
            )

        invoice = SubscriptionInvoiceRepository.get_invoice_for_admin(
            payment_id=payment_id,
        )
        if invoice is None or not SubscriptionInvoiceService.is_invoice_available(
            invoice.payment,
            company_id=invoice.company_id,
        ):
            raise NotFound("The invoice is not available.")
        return invoice

    @staticmethod
    def is_invoice_available(
        payment,
        company_id,
        has_unresolved_recovery=None,
    ):
        if has_unresolved_recovery is None:
            has_unresolved_recovery = (
                SubscriptionInvoiceRepository
                .has_unresolved_recovery_for_payment(payment.pk)
            )
        invoice = getattr(payment, "invoice", None)
        if (
            invoice is None
            or payment.status != Payment.PaymentStatus.SUCCESS
            or payment.payment_type
            not in SubscriptionInvoiceService.ALLOWED_PAYMENT_TYPES
            or payment.company_id != company_id
            or invoice.company_id != company_id
            or invoice.payment_id != payment.pk
            or invoice.payment_type_snapshot != payment.payment_type
            or payment.order_creation_status
            == Payment.OrderCreationStatus.AMBIGUOUS
            or has_unresolved_recovery
        ):
            return False

        if payment.payment_type == Payment.PaymentType.SUBSCRIPTION:
            subscription = getattr(payment, "subscription", None)
            if (
                subscription is None
                or subscription.company_id != company_id
                or payment.subscription_transaction_kind
                not in (
                    Payment.SubscriptionTransactionKind.NEW_SUBSCRIPTION,
                    Payment.SubscriptionTransactionKind.RENEWAL,
                )
                or payment.subscription_plan_name_snapshot
                not in SubscriptionPlan.PlanType.values
                or payment.subscription_billing_interval_snapshot
                not in SubscriptionPlan.BillingInterval.values
            ):
                return False

            renewal = getattr(payment, "subscription_renewal", None)
            if (
                payment.subscription_transaction_kind
                == Payment.SubscriptionTransactionKind.NEW_SUBSCRIPTION
            ):
                return renewal is None
            return bool(
                renewal is not None
                and renewal.payment_id == payment.pk
                and renewal.subscription_id == subscription.pk
                and renewal.applied_at is not None
                and renewal.period_start is not None
                and renewal.period_end is not None
                and renewal.period_end > renewal.period_start
            )

        if payment.payment_type == Payment.PaymentType.SUBSCRIPTION_UPGRADE:
            upgrade = getattr(payment, "subscription_upgrade", None)
            return bool(
                upgrade is not None
                and upgrade.payment_id == payment.pk
                and upgrade.subscription_id == payment.subscription_id
                and upgrade.subscription.company_id == company_id
                and upgrade.status == SubscriptionUpgrade.UpgradeStatus.APPLIED
            )

        downgrade = getattr(payment, "subscription_downgrade", None)
        return bool(
            downgrade is not None
            and downgrade.payment_id == payment.pk
            and downgrade.subscription_id == payment.subscription_id
            and downgrade.subscription.company_id == company_id
            and downgrade.status
            == SubscriptionDowngrade.DowngradeStatus.APPLIED
        )

    @staticmethod
    @transaction.atomic
    def issue_invoice(payment):
        if not isinstance(payment, Payment) or payment.pk is None:
            raise SubscriptionInvoiceIssuanceError(
                "A saved payment is required to issue an invoice."
            )

        try:
            locked_payment = Payment.objects.select_for_update().get(
                pk=payment.pk
            )
        except Payment.DoesNotExist as error:
            raise SubscriptionInvoiceIssuanceError(
                "The payment no longer exists."
            ) from error

        if locked_payment.status != Payment.PaymentStatus.SUCCESS:
            raise SubscriptionInvoiceIssuanceError(
                "Invoices can only be issued for successful payments."
            )
        if locked_payment.payment_type not in (
            SubscriptionInvoiceService.ALLOWED_PAYMENT_TYPES
        ):
            raise SubscriptionInvoiceIssuanceError(
                "This payment type is not supported for invoicing."
            )
        if (
            locked_payment.paid_at is None
            or not timezone.is_aware(locked_payment.paid_at)
            or locked_payment.paid_at > timezone.now()
        ):
            raise SubscriptionInvoiceIssuanceError(
                "The payment must have a valid, timezone-aware payment date."
            )
        if locked_payment.company_id is None:
            raise SubscriptionInvoiceIssuanceError(
                "The payment has no valid company."
            )
        try:
            company = locked_payment.company
        except Company.DoesNotExist as error:
            raise SubscriptionInvoiceIssuanceError(
                "The payment company could not be found."
            ) from error

        if locked_payment.order_creation_status == (
            Payment.OrderCreationStatus.AMBIGUOUS
        ):
            raise SubscriptionInvoiceIssuanceError(
                "The payment has an unresolved order-creation recovery."
            )
        if (
            SubscriptionUpgradeRepository
            .get_open_order_creation_recovery_for_payment(
                locked_payment.pk
            )
            is not None
        ):
            raise SubscriptionInvoiceIssuanceError(
                "The payment has an unresolved order-creation recovery."
            )
        if SubscriptionUpgradeRecovery.objects.filter(
            payment_id=locked_payment.pk,
            status=SubscriptionUpgradeRecovery.RecoveryStatus.OPEN,
        ).exists():
            raise SubscriptionInvoiceIssuanceError(
                "The payment has an unresolved upgrade recovery."
            )

        if (
            locked_payment.payment_type
            == Payment.PaymentType.SUBSCRIPTION_UPGRADE
        ):
            upgrade = SubscriptionUpgradeRepository.get_for_payment(
                locked_payment.pk
            )
            if (
                upgrade is not None
                and upgrade.status
                == SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW
            ):
                raise SubscriptionInvoiceIssuanceError(
                    "The upgrade payment is awaiting manual review."
                )
        elif (
            locked_payment.payment_type
            == Payment.PaymentType.SUBSCRIPTION_DOWNGRADE
        ):
            downgrade = SubscriptionDowngradeRepository.get_for_payment(
                locked_payment.pk
            )
            if (
                downgrade is not None
                and downgrade.status
                == SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW
            ):
                raise SubscriptionInvoiceIssuanceError(
                    "The downgrade payment is awaiting manual review."
                )

        existing_invoice = (
            SubscriptionInvoiceRepository.get_invoice_by_payment(
                locked_payment.pk
            )
        )
        if existing_invoice is not None:
            if existing_invoice.company_id != locked_payment.company_id:
                raise SubscriptionInvoiceIssuanceError(
                    "The existing invoice company does not match the payment."
                )
            return existing_invoice

        company_name = SubscriptionInvoiceService._require_snapshot(
            company.company_name,
            "company name",
        )
        contact_person = SubscriptionInvoiceService._require_snapshot(
            company.contact_person,
            "company contact person",
        )
        address = SubscriptionInvoiceService._require_snapshot(
            company.address,
            "company address",
        )
        description = SubscriptionInvoiceService._get_transaction_description(
            locked_payment
        )
        currency = SubscriptionInvoiceService._require_snapshot(
            locked_payment.currency,
            "payment currency",
        ).upper()
        if locked_payment.amount is None or locked_payment.amount <= 0:
            raise SubscriptionInvoiceIssuanceError(
                "The payment amount is invalid for an invoice."
            )

        try:
            with transaction.atomic():
                invoice_number = (
                    SubscriptionInvoiceNumberService
                    .allocate_next_invoice_number()
                )
                invoice = SubscriptionInvoiceRepository.create_invoice(
                    payment=locked_payment,
                    company=company,
                    invoice_number=invoice_number,
                    issue_date=timezone.localdate(),
                    company_name_snapshot=company_name,
                    contact_person_snapshot=contact_person,
                    address_snapshot=address,
                    payment_type_snapshot=locked_payment.payment_type,
                    transaction_description_snapshot=description,
                    amount_snapshot=locked_payment.amount,
                    currency_snapshot=currency,
                    payment_date_snapshot=locked_payment.paid_at,
                    razorpay_order_id_snapshot=(
                        locked_payment.razorpay_order_id or None
                    ),
                    razorpay_payment_id_snapshot=(
                        locked_payment.razorpay_payment_id or None
                    ),
                )
        except IntegrityError:
            concurrent_invoice = (
                SubscriptionInvoiceRepository.get_invoice_by_payment(
                    locked_payment.pk
                )
            )
            if concurrent_invoice is None:
                raise
            if concurrent_invoice.company_id != locked_payment.company_id:
                raise SubscriptionInvoiceIssuanceError(
                    "The existing invoice company does not match the payment."
                )
            return concurrent_invoice

        if invoice.company_id != locked_payment.company_id:
            raise SubscriptionInvoiceIssuanceError(
                "The invoice company does not match the payment company."
            )
        return invoice

    @staticmethod
    def _get_transaction_description(payment):
        if payment.subscription_id is None:
            raise SubscriptionInvoiceIssuanceError(
                "The payment has no subscription snapshot."
            )
        try:
            subscription = Subscription.objects.get(
                pk=payment.subscription_id
            )
        except Subscription.DoesNotExist as error:
            raise SubscriptionInvoiceIssuanceError(
                "The payment subscription could not be found."
            ) from error

        if subscription.company_id != payment.company_id:
            raise SubscriptionInvoiceIssuanceError(
                "The payment company does not match its subscription company."
            )

        if payment.payment_type == Payment.PaymentType.SUBSCRIPTION:
            transaction_kind = payment.subscription_transaction_kind
            if transaction_kind not in (
                Payment.SubscriptionTransactionKind.NEW_SUBSCRIPTION,
                Payment.SubscriptionTransactionKind.RENEWAL,
            ):
                raise SubscriptionInvoiceIssuanceError(
                    "The subscription payment transaction kind is missing "
                    "or invalid."
                )

            plan_name = SubscriptionInvoiceService._require_snapshot(
                payment.subscription_plan_name_snapshot,
                "payment subscription plan name",
            )
            if plan_name not in SubscriptionPlan.PlanType.values:
                raise SubscriptionInvoiceIssuanceError(
                    "The payment subscription plan name snapshot is invalid."
                )
            billing_interval = (
                SubscriptionInvoiceService._require_snapshot(
                    payment.subscription_billing_interval_snapshot,
                    "payment subscription billing interval",
                )
            )
            if billing_interval not in (
                SubscriptionPlan.BillingInterval.values
            ):
                raise SubscriptionInvoiceIssuanceError(
                    "The payment subscription billing interval snapshot "
                    "is invalid."
                )

            if (
                transaction_kind
                == Payment.SubscriptionTransactionKind.RENEWAL
            ):
                renewal = SubscriptionRenewalRepository.get_for_payment(
                    payment.pk
                )
                if renewal is None:
                    raise SubscriptionInvoiceIssuanceError(
                        "The renewal payment has no renewal record."
                    )
                if (
                    renewal.payment_id != payment.pk
                    or renewal.subscription_id != subscription.pk
                    or renewal.applied_at is None
                    or renewal.period_start is None
                    or renewal.period_end is None
                    or renewal.period_end <= renewal.period_start
                ):
                    raise SubscriptionInvoiceIssuanceError(
                        "The renewal record does not contain a valid applied "
                        "billing period."
                    )
                description_kind = "Subscription renewal"
            else:
                if SubscriptionRenewalRepository.get_for_payment(
                    payment.pk
                ) is not None:
                    raise SubscriptionInvoiceIssuanceError(
                        "A new subscription payment cannot have a renewal "
                        "record."
                    )
                description_kind = "New subscription"

            description = (
                f"{description_kind}: {plan_name} ({billing_interval})"
            )
            if (
                transaction_kind
                == Payment.SubscriptionTransactionKind.RENEWAL
            ):
                description += (
                    f", {renewal.period_start.isoformat()} to "
                    f"{renewal.period_end.isoformat()}"
                )
            return description

        if payment.payment_type == Payment.PaymentType.SUBSCRIPTION_UPGRADE:
            upgrade = SubscriptionUpgradeRepository.get_for_payment(
                payment.pk
            )
            if upgrade is None:
                raise SubscriptionInvoiceIssuanceError(
                    "The payment has no subscription upgrade snapshot."
                )
            if (
                upgrade.subscription_id != subscription.pk
                or upgrade.source_subscription_version
                != payment.subscription_version
            ):
                raise SubscriptionInvoiceIssuanceError(
                    "The upgrade snapshot does not match the payment."
                )
            if upgrade.status != SubscriptionUpgrade.UpgradeStatus.APPLIED:
                raise SubscriptionInvoiceIssuanceError(
                    "The upgrade must be applied before it can be invoiced."
                )
            if (
                payment.amount != upgrade.upgrade_amount
                or (payment.currency or "").strip().upper()
                != (upgrade.target_plan_currency or "").strip().upper()
            ):
                raise SubscriptionInvoiceIssuanceError(
                    "The upgrade snapshot does not match the payment amount "
                    "and currency."
                )
            source_name = SubscriptionInvoiceService._require_snapshot(
                upgrade.source_plan_name,
                "upgrade source plan name",
            )
            target_name = SubscriptionInvoiceService._require_snapshot(
                upgrade.target_plan_name,
                "upgrade target plan name",
            )
            source_interval = SubscriptionInvoiceService._require_snapshot(
                upgrade.source_billing_interval,
                "upgrade source billing interval",
            )
            target_interval = SubscriptionInvoiceService._require_snapshot(
                upgrade.target_billing_interval,
                "upgrade target billing interval",
            )
            return (
                f"Subscription upgrade: {source_name} ({source_interval}) "
                f"to {target_name} ({target_interval})"
            )

        if payment.payment_type == Payment.PaymentType.SUBSCRIPTION_DOWNGRADE:
            downgrade = SubscriptionDowngradeRepository.get_for_payment(
                payment.pk
            )
            if downgrade is None:
                raise SubscriptionInvoiceIssuanceError(
                    "The payment has no subscription downgrade snapshot."
                )
            if (
                downgrade.subscription_id != subscription.pk
                or downgrade.source_subscription_version
                != payment.subscription_version
            ):
                raise SubscriptionInvoiceIssuanceError(
                    "The downgrade snapshot does not match the payment."
                )
            if (
                downgrade.status
                != SubscriptionDowngrade.DowngradeStatus.APPLIED
            ):
                raise SubscriptionInvoiceIssuanceError(
                    "The downgrade must be applied before it can be invoiced."
                )
            if (
                payment.amount != downgrade.target_plan_price
                or (payment.currency or "").strip().upper()
                != (downgrade.target_plan_currency or "").strip().upper()
            ):
                raise SubscriptionInvoiceIssuanceError(
                    "The downgrade snapshot does not match the payment "
                    "amount and currency."
                )
            source_name = SubscriptionInvoiceService._require_snapshot(
                downgrade.source_plan_name,
                "downgrade source plan name",
            )
            target_name = SubscriptionInvoiceService._require_snapshot(
                downgrade.target_plan_name,
                "downgrade target plan name",
            )
            source_interval = SubscriptionInvoiceService._require_snapshot(
                downgrade.source_billing_interval,
                "downgrade source billing interval",
            )
            target_interval = SubscriptionInvoiceService._require_snapshot(
                downgrade.target_billing_interval,
                "downgrade target billing interval",
            )
            return (
                f"Subscription downgrade: {source_name} ({source_interval}) "
                f"to {target_name} ({target_interval})"
            )

        raise SubscriptionInvoiceIssuanceError(
            "This payment type is not supported for invoicing."
        )

    @staticmethod
    def _require_snapshot(value, field_name):
        if value is None or not str(value).strip():
            raise SubscriptionInvoiceIssuanceError(
                f"The {field_name} snapshot is missing."
            )
        return str(value).strip()
