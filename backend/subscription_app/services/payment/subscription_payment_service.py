from decimal import Decimal

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError

from subscription_app.models import (
    Payment,
    Subscription,
    SubscriptionDowngrade,
    SubscriptionUpgrade,
)
from subscription_app.repositories.payment.subscription_payment_repository import (
    SubscriptionPaymentRepository,
)
from subscription_app.repositories.subscription.subscription_upgrade_repository import (
    SubscriptionUpgradeRepository,
)
from subscription_app.services.subscription.subscription_service import (
    SubscriptionService,
)
from admin_app.services.notification.subscription_notification_service import (
    AdminSubscriptionNotificationService,
)
from subscription_app.services.payment.subscription_invoice_service import (
    SubscriptionInvoiceService,
)


ZERO_DECIMAL_CURRENCIES = frozenset({
    "BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF", "KRW",
    "PYG", "RWF", "UGX", "VND", "VUV", "XAF", "XOF", "XPF",
})
THREE_DECIMAL_CURRENCIES = frozenset({
    "BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND",
})


class SubscriptionPaymentConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "The payment cannot be applied to this subscription."
    default_code = "subscription_payment_conflict"


class SubscriptionPaymentService:

    @staticmethod
    def get_minor_amount(amount, currency, field_name="payment"):
        if amount is None:
            raise ValidationError(
                {field_name: "The stored amount is missing."}
            )

        amount = Decimal(amount)
        if not amount.is_finite() or amount <= 0:
            raise ValidationError(
                {field_name: "The amount must be greater than zero."}
            )

        currency = (currency or "").strip().upper()
        if (
            len(currency) != 3
            or not currency.isascii()
            or not currency.isalpha()
        ):
            raise ValidationError(
                {field_name: "The currency is invalid."}
            )

        if currency in ZERO_DECIMAL_CURRENCIES:
            multiplier = Decimal("1")
        elif currency in THREE_DECIMAL_CURRENCIES:
            multiplier = Decimal("1000")
        else:
            multiplier = Decimal("100")

        minor_amount = amount * multiplier
        if minor_amount != minor_amount.to_integral_value():
            raise ValidationError(
                {field_name: "The amount is invalid for its currency."}
            )
        return int(minor_amount), currency

    @staticmethod
    @transaction.atomic
    def finalize_captured_payment(
        payment,
        subscription,
        razorpay_order_id,
        razorpay_payment_id,
        captured_at=None,
    ):
        if (
            payment.payment_type != Payment.PaymentType.SUBSCRIPTION
            or payment.subscription_id != subscription.pk
            or payment.company_id != subscription.company_id
            or payment.razorpay_order_id != razorpay_order_id
            or payment.subscription_version is None
        ):
            raise SubscriptionPaymentConflict()

        if payment.status == Payment.PaymentStatus.SUCCESS:
            if payment.razorpay_payment_id != razorpay_payment_id:
                raise SubscriptionPaymentConflict(
                    "This order has already been processed with another payment."
                )
            SubscriptionInvoiceService.issue_invoice(payment)
            return payment, subscription, False

        if (
            payment.status != Payment.PaymentStatus.PENDING
            or payment.razorpay_payment_id is not None
            or subscription.status != Subscription.SubscriptionStatus.PENDING
            or subscription.selection_version != payment.subscription_version
            or subscription.plan_price != payment.amount
            or (subscription.plan_currency or "").strip().upper()
            != (payment.currency or "").strip().upper()
        ):
            raise SubscriptionPaymentConflict(
                "The pending payment no longer matches its subscription."
            )

        captured_at = captured_at or timezone.now()
        payment.status = Payment.PaymentStatus.SUCCESS
        payment.razorpay_payment_id = razorpay_payment_id
        payment.paid_at = captured_at
        SubscriptionPaymentRepository.save_payment(
            payment=payment,
            update_fields=[
                "status",
                "razorpay_payment_id",
                "paid_at",
                "updated_at",
            ],
        )

        try:
            subscription = SubscriptionService.activate_pending_subscription(
                subscription=subscription,
                subscription_version=payment.subscription_version,
                payment_amount=payment.amount,
                payment_currency=payment.currency,
                activated_at=captured_at,
            )
        except DjangoValidationError as error:
            detail = (
                error.message_dict
                if hasattr(error, "message_dict")
                else error.messages
            )
            raise SubscriptionPaymentConflict(detail) from error

        from subscription_app.services.subscription.subscription_renewal_service import (
            SubscriptionRenewalService,
        )

        SubscriptionRenewalService.ensure_current_monthly_credit_allowance(
            subscription,
            captured_at,
        )
        SubscriptionInvoiceService.issue_invoice(payment)
        AdminSubscriptionNotificationService.purchased(
            subscription=subscription,
            payment=payment,
        )
        return payment, subscription, True

    @staticmethod
    @transaction.atomic
    def record_captured_upgrade_payment(
        payment,
        subscription,
        upgrade,
        razorpay_order_id,
        razorpay_payment_id,
        captured_at=None,
    ):
        if (
            payment.payment_type
            != Payment.PaymentType.SUBSCRIPTION_UPGRADE
            or payment.subscription_id != subscription.pk
            or payment.company_id != subscription.company_id
            or payment.razorpay_order_id != razorpay_order_id
            or payment.subscription_version
            != upgrade.source_subscription_version
            or upgrade.payment_id != payment.pk
            or upgrade.subscription_id != subscription.pk
            or payment.amount != upgrade.upgrade_amount
            or (payment.currency or "").strip().upper()
            != upgrade.target_plan_currency
        ):
            raise SubscriptionPaymentConflict()

        if payment.status == Payment.PaymentStatus.SUCCESS:
            if payment.razorpay_payment_id != razorpay_payment_id:
                raise SubscriptionPaymentConflict(
                    "This order has already been processed with another payment."
                )
            if upgrade.status in (
                SubscriptionUpgrade.UpgradeStatus.CAPTURED,
                SubscriptionUpgrade.UpgradeStatus.APPLIED,
            ):
                return payment, upgrade, False
            raise SubscriptionPaymentConflict()

        if (
            payment.status != Payment.PaymentStatus.PENDING
            or payment.razorpay_payment_id is not None
            or upgrade.status != SubscriptionUpgrade.UpgradeStatus.PENDING
        ):
            raise SubscriptionPaymentConflict()

        captured_at = captured_at or timezone.now()
        payment.status = Payment.PaymentStatus.SUCCESS
        payment.razorpay_payment_id = razorpay_payment_id
        payment.paid_at = captured_at
        SubscriptionPaymentRepository.save_payment(
            payment=payment,
            update_fields=[
                "status",
                "razorpay_payment_id",
                "paid_at",
                "updated_at",
            ],
        )

        upgrade.status = SubscriptionUpgrade.UpgradeStatus.CAPTURED
        upgrade.captured_at = captured_at
        SubscriptionUpgradeRepository.save_upgrade(
            upgrade,
            update_fields=["status", "captured_at", "updated_at"],
        )
        return payment, upgrade, True

    @staticmethod
    @transaction.atomic
    def record_captured_downgrade_payment(
        payment,
        subscription,
        downgrade,
        razorpay_order_id,
        razorpay_payment_id,
        captured_at=None,
    ):
        if (
            payment.payment_type
            != Payment.PaymentType.SUBSCRIPTION_DOWNGRADE
            or payment.subscription_id != subscription.pk
            or payment.company_id != subscription.company_id
            or payment.razorpay_order_id != razorpay_order_id
            or payment.subscription_version
            != downgrade.source_subscription_version
            or payment.amount != downgrade.target_plan_price
            or (payment.currency or "").strip().upper()
            != downgrade.target_plan_currency
            or downgrade.payment_id != payment.pk
            or downgrade.subscription_id != subscription.pk
        ):
            raise SubscriptionPaymentConflict(
                "The downgrade payment does not match its stored quote."
            )

        if payment.status == Payment.PaymentStatus.SUCCESS:
            if payment.razorpay_payment_id != razorpay_payment_id:
                raise SubscriptionPaymentConflict(
                    "This order has already been processed with another payment."
                )
            if downgrade.status in (
                SubscriptionDowngrade.DowngradeStatus.CAPTURED,
                SubscriptionDowngrade.DowngradeStatus.PENDING,
                SubscriptionDowngrade.DowngradeStatus.APPLIED,
            ):
                return payment, downgrade, False
            raise SubscriptionPaymentConflict(
                "The captured downgrade payment is not recoverable."
            )

        if (
            payment.status != Payment.PaymentStatus.PENDING
            or payment.razorpay_payment_id is not None
            or downgrade.status
            != SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING
        ):
            raise SubscriptionPaymentConflict(
                "The downgrade payment attempt is no longer pending."
            )

        captured_at = captured_at or timezone.now()
        payment.status = Payment.PaymentStatus.SUCCESS
        payment.razorpay_payment_id = razorpay_payment_id
        payment.paid_at = captured_at
        payment.failure_reason = ""
        SubscriptionPaymentRepository.save_payment(
            payment,
            update_fields=[
                "status",
                "razorpay_payment_id",
                "paid_at",
                "failure_reason",
                "updated_at",
            ],
        )
        downgrade.status = SubscriptionDowngrade.DowngradeStatus.CAPTURED
        downgrade.save(update_fields=["status", "updated_at"])
        return payment, downgrade, True
