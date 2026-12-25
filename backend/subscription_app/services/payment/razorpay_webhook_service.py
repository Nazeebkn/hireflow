import json
import logging

import razorpay
from django.conf import settings
from django.db import transaction
from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError
from razorpay.errors import SignatureVerificationError

from subscription_app.models import (
    Payment,
    SubscriptionDowngrade,
    SubscriptionRenewal,
    SubscriptionUpgrade,
)
from subscription_app.repositories.payment.subscription_payment_repository import (
    SubscriptionPaymentRepository,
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
from subscription_app.services.payment.ai_credit_purchase_service import (
    AICreditPurchaseReviewRequired,
    AICreditPurchaseService,
)
from subscription_app.services.payment.subscription_payment_service import (
    SubscriptionPaymentService,
)
from subscription_app.services.subscription.subscription_renewal_service import (
    SubscriptionRenewalService,
)
from subscription_app.services.subscription.subscription_upgrade_service import (
    SubscriptionUpgradeApplicationPending,
    SubscriptionUpgradeService,
)
from subscription_app.services.subscription.subscription_downgrade_service import (
    SubscriptionDowngradeService,
)

logger = logging.getLogger(__name__)


class RazorpayWebhookConfigurationError(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "Razorpay webhook verification is not configured."
    default_code = "razorpay_webhook_not_configured"


class RazorpayWebhookService:

    @staticmethod
    def _parse_payment_capture_event(raw_body):
        try:
            event = json.loads(raw_body)
        except (json.JSONDecodeError, UnicodeDecodeError, TypeError) as error:
            raise ValidationError("The webhook payload is invalid.") from error

        if not isinstance(event, dict) or not isinstance(
            event.get("event"),
            str,
        ):
            raise ValidationError("The webhook event is invalid.")

        if event["event"] != "payment.captured":
            return None

        try:
            payment = event["payload"]["payment"]["entity"]
        except (KeyError, TypeError) as error:
            raise ValidationError(
                "The captured payment details are missing."
            ) from error

        if not isinstance(payment, dict):
            raise ValidationError(
                "The captured payment details are invalid."
            )

        order_id = payment.get("order_id")
        payment_id = payment.get("id")
        amount = payment.get("amount")
        currency = payment.get("currency")
        if (
            not isinstance(order_id, str)
            or not order_id
            or not isinstance(payment_id, str)
            or not payment_id
            or isinstance(amount, bool)
            or not isinstance(amount, int)
            or amount <= 0
            or not isinstance(currency, str)
            or len(currency) != 3
            or not currency.isascii()
            or not currency.isalpha()
            or payment.get("status") != "captured"
        ):
            raise ValidationError(
                "The captured payment details are invalid."
            )

        captured_at = (
            SubscriptionRenewalService.parse_provider_capture_timestamp(
                payment.get("captured_at")
            )
            or SubscriptionRenewalService.parse_provider_capture_timestamp(
                event.get("created_at")
            )
        )

        return {
            "order_id": order_id,
            "payment_id": payment_id,
            "amount": amount,
            "currency": currency.upper(),
            "captured_at": captured_at,
        }

    @staticmethod
    def _verify_signature(raw_body, signature):
        webhook_secret = settings.RAZORPAY_WEBHOOK_SECRET
        if not webhook_secret:
            raise RazorpayWebhookConfigurationError()
        if not signature:
            raise ValidationError(
                {"razorpay_signature": "Webhook signature is required."}
            )

        try:
            signature_body = raw_body.decode("utf-8")
        except (AttributeError, UnicodeDecodeError) as error:
            raise ValidationError(
                "The webhook payload must be valid UTF-8."
            ) from error

        try:
            razorpay.Client().utility.verify_webhook_signature(
                signature_body,
                signature,
                webhook_secret,
            )
        except SignatureVerificationError as error:
            logger.warning("Rejected Razorpay webhook with invalid signature.")
            raise ValidationError(
                {"razorpay_signature": "Webhook signature is invalid."}
            ) from error

    @staticmethod
    def process_event(raw_body, signature):
        RazorpayWebhookService._verify_signature(raw_body, signature)
        capture = RazorpayWebhookService._parse_payment_capture_event(
            raw_body
        )
        if capture is None:
            return {"result": "ignored"}

        company_id = SubscriptionPaymentRepository.get_company_id_for_order(
            capture["order_id"]
        )
        if company_id is None:
            return {"result": "ignored"}

        upgrade_id_to_apply = None
        downgrade_id_to_schedule = None
        with transaction.atomic():
            company = SubscriptionPaymentRepository.get_company_for_update(
                company_id
            )
            if company is None:
                return {"result": "ignored"}

            payment = (
                SubscriptionPaymentRepository.get_payment_for_update(
                    order_id=capture["order_id"],
                    company_id=company.pk,
                )
            )
            if (
                payment is None
                or payment.payment_type not in (
                    Payment.PaymentType.SUBSCRIPTION,
                    Payment.PaymentType.SUBSCRIPTION_UPGRADE,
                    Payment.PaymentType.SUBSCRIPTION_DOWNGRADE,
                    Payment.PaymentType.AI_CREDIT_PACK,
                )
            ):
                return {"result": "ignored"}

            if payment.payment_type == Payment.PaymentType.AI_CREDIT_PACK:
                try:
                    result = (
                        AICreditPurchaseService.finalize_captured_payment(
                            payment=payment,
                            company=company,
                            razorpay_order_id=capture["order_id"],
                            razorpay_payment_id=capture["payment_id"],
                            captured_amount=capture["amount"],
                            captured_currency=capture["currency"],
                            captured_at=capture["captured_at"],
                        )
                    )
                except AICreditPurchaseReviewRequired as error:
                    logger.error(
                        "Captured AI credit purchase %s requires review: %s",
                        payment.pk,
                        error.detail,
                    )
                    return {
                        "result": "manual_review",
                        "recovery_reason": str(error.detail),
                    }
                return {"result": result["result"]}

            subscription = None
            if payment.subscription_id is not None:
                subscription = (
                    SubscriptionRepository.get_subscription_for_update(
                        subscription_id=payment.subscription_id,
                        company_id=company.pk,
                    )
                )
            is_upgrade_payment = (
                payment.payment_type
                == Payment.PaymentType.SUBSCRIPTION_UPGRADE
            )
            is_downgrade_payment = (
                payment.payment_type
                == Payment.PaymentType.SUBSCRIPTION_DOWNGRADE
            )
            if subscription is None and not is_upgrade_payment:
                recovery = (
                    SubscriptionUpgradeService
                    .record_unmatched_captured_payment(
                        payment=payment,
                        razorpay_order_id=capture["order_id"],
                        razorpay_payment_id=capture["payment_id"],
                        captured_amount=capture["amount"],
                        captured_currency=capture["currency"],
                        reason=(
                            "Razorpay confirmed capture, but the linked "
                            "subscription is unavailable. No resources were "
                            "activated; support review is required."
                        ),
                        preserve_payment_state=True,
                    )
                )
                return {
                    "result": "manual_review",
                    "recovery_reason": recovery.recovery_reason,
                }

            try:
                expected_amount, expected_currency = (
                    SubscriptionPaymentService.get_minor_amount(
                        amount=payment.amount,
                        currency=payment.currency,
                    )
                )
            except ValidationError:
                recovery = (
                    SubscriptionUpgradeService
                    .record_unmatched_captured_payment(
                        payment=payment,
                        razorpay_order_id=capture["order_id"],
                        razorpay_payment_id=capture["payment_id"],
                        captured_amount=capture["amount"],
                        captured_currency=capture["currency"],
                        reason=(
                            "Razorpay confirmed capture, but the stored "
                            "payment amount or currency is invalid. The "
                            "payment cannot be safely applied; support review "
                            "is required."
                        ),
                        preserve_payment_state=True,
                    )
                )
                return {
                    "result": "manual_review",
                    "recovery_reason": recovery.recovery_reason,
                }
            if (
                capture["amount"] != expected_amount
                or capture["currency"] != expected_currency
            ):
                logger.warning(
                    "Captured payment with mismatched amount/currency "
                    "for local order %s.",
                    capture["order_id"],
                )
                if is_upgrade_payment:
                    recovery = (
                        SubscriptionUpgradeService
                        .record_unmatched_captured_payment(
                            payment=payment,
                            razorpay_order_id=capture["order_id"],
                            razorpay_payment_id=capture["payment_id"],
                            captured_amount=capture["amount"],
                            captured_currency=capture["currency"],
                            reason=(
                                "Razorpay confirmed capture, but its amount "
                                "or currency does not match the stored "
                                "payment quote. No upgrade was applied; "
                                "support review is required."
                            ),
                        )
                    )
                    return {
                        "result": "manual_review",
                        "recovery_reason": recovery.recovery_reason,
                    }
                recovery = (
                    SubscriptionUpgradeService
                    .record_unmatched_captured_payment(
                        payment=payment,
                        razorpay_order_id=capture["order_id"],
                        razorpay_payment_id=capture["payment_id"],
                        captured_amount=capture["amount"],
                        captured_currency=capture["currency"],
                        reason=(
                            "Razorpay confirmed a capture whose amount or "
                            "currency does not match the stored payment. "
                            "No subscription activation was applied; support "
                            "review is required."
                        ),
                        preserve_payment_state=True,
                    )
                )
                return {
                    "result": "manual_review",
                    "recovery_reason": recovery.recovery_reason,
                }

            if payment.status == Payment.PaymentStatus.PENDING:
                from company_app.services.payment.company_subscription_payment_service import (
                    CompanySubscriptionPaymentService,
                )

                checkout_block_reason = (
                    CompanySubscriptionPaymentService
                    ._company_checkout_block_reason(
                        company.pk,
                        exclude_subscription_id=(
                            payment.subscription_id
                            if is_upgrade_payment or is_downgrade_payment
                            else None
                        ),
                    )
                )
                if checkout_block_reason:
                    recovery = (
                        SubscriptionUpgradeService
                        .record_unmatched_captured_payment(
                            payment=payment,
                            razorpay_order_id=capture["order_id"],
                            razorpay_payment_id=capture["payment_id"],
                            captured_amount=capture["amount"],
                            captured_currency=capture["currency"],
                            reason=checkout_block_reason,
                            preserve_payment_state=True,
                        )
                    )
                    return {
                        "result": "manual_review",
                        "recovery_reason": recovery.recovery_reason,
                    }

            if payment.status == Payment.PaymentStatus.SUCCESS:
                if payment.razorpay_payment_id == capture["payment_id"]:
                    if (
                        is_upgrade_payment
                    ):
                        upgrade = (
                            SubscriptionUpgradeRepository.get_for_payment(
                                payment.pk,
                                for_update=True,
                            )
                        )
                        if upgrade is None:
                            recovery = (
                                SubscriptionUpgradeService
                                .record_unmatched_captured_payment(
                                    payment=payment,
                                    razorpay_order_id=capture["order_id"],
                                    razorpay_payment_id=capture["payment_id"],
                                    captured_amount=capture["amount"],
                                    captured_currency=capture["currency"],
                                    reason=(
                                        "Razorpay confirmed capture, but the "
                                        "original upgrade quote record is "
                                        "missing. The payment and provider "
                                        "identifiers are retained for support "
                                        "review; no upgrade will be applied "
                                        "without the original quote."
                                    ),
                                )
                            )
                            return {
                                "result": "manual_review",
                                "recovery_reason": recovery.recovery_reason,
                            }
                        if (
                            upgrade.status
                            == SubscriptionUpgrade.UpgradeStatus.APPLIED
                        ):
                            return {"result": "duplicate"}
                        if (
                            upgrade.status
                            == SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW
                        ):
                            return {
                                "result": "manual_review",
                                "recovery_reason": upgrade.recovery_reason,
                            }
                        if (
                            upgrade.status
                            != SubscriptionUpgrade.UpgradeStatus.CAPTURED
                        ):
                            SubscriptionUpgradeService.mark_manual_review(
                                upgrade,
                                "Razorpay capture is confirmed, but the "
                                "upgrade record is not in a recoverable "
                                "captured state. Support must decide whether "
                                "to grant an equivalent upgrade or pursue a "
                                "refund.",
                            )
                            return {
                                "result": "manual_review",
                                "recovery_reason": upgrade.recovery_reason,
                            }
                        upgrade_id_to_apply = upgrade.pk
                    elif is_downgrade_payment:
                        downgrade = (
                            SubscriptionDowngradeRepository
                            .get_for_payment(
                                payment.pk,
                                for_update=True,
                            )
                        )
                        if downgrade is None:
                            return {
                                "result": "manual_review",
                                "recovery_reason": (
                                    "Razorpay confirmed capture, but the "
                                    "downgrade payment record is missing."
                                ),
                            }
                        if downgrade.status in (
                            SubscriptionDowngrade.DowngradeStatus.CAPTURED,
                        ):
                            downgrade_id_to_schedule = downgrade.pk
                        elif downgrade.status in (
                            SubscriptionDowngrade.DowngradeStatus.PENDING,
                            SubscriptionDowngrade.DowngradeStatus.APPLIED,
                        ):
                            return {"result": "duplicate"}
                        elif (
                            downgrade.status
                            == SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW
                        ):
                            return {
                                "result": "manual_review",
                                "recovery_reason": (
                                    downgrade.resolution_reason
                                ),
                            }
                        else:
                            SubscriptionDowngradeService._mark_manual_review(
                                downgrade,
                                "Razorpay confirmed capture, but the "
                                "downgrade attempt is no longer in a "
                                "recoverable state. Support review is "
                                "required.",
                            )
                            return {
                                "result": "manual_review",
                                "recovery_reason": (
                                    downgrade.resolution_reason
                                ),
                            }
                    else:
                        return {"result": "duplicate"}
                else:
                    logger.warning(
                        "Received a different captured payment for an "
                        "already processed "
                        "order %s.",
                        capture["order_id"],
                    )
                    if is_upgrade_payment:
                        recovery = (
                            SubscriptionUpgradeService
                            .record_unmatched_captured_payment(
                                payment=payment,
                                razorpay_order_id=capture["order_id"],
                                razorpay_payment_id=capture["payment_id"],
                                captured_amount=capture["amount"],
                                captured_currency=capture["currency"],
                                reason=(
                                    "Razorpay confirmed an additional "
                                    "captured payment for an order whose "
                                    "Payment row already records a different "
                                    "payment ID. No second upgrade was "
                                    "applied; support review is required."
                                ),
                            )
                        )
                        return {
                            "result": "manual_review",
                            "recovery_reason": recovery.recovery_reason,
                        }
                    if is_downgrade_payment:
                        downgrade = (
                            SubscriptionDowngradeRepository
                            .get_for_payment(
                                payment.pk,
                                for_update=True,
                            )
                        )
                        if downgrade is not None:
                            SubscriptionDowngradeService._mark_manual_review(
                                downgrade,
                                "Razorpay confirmed an additional capture "
                                "for an order whose Payment row records a "
                                "different payment ID. The captured payment "
                                "was not applied; support review is required.",
                            )
                        return {
                            "result": "manual_review",
                            "recovery_reason": (
                                downgrade.resolution_reason
                                if downgrade is not None
                                else "The captured payment requires support "
                                "review."
                            ),
                        }
                    recovery = (
                        SubscriptionUpgradeService
                        .record_unmatched_captured_payment(
                            payment=payment,
                            razorpay_order_id=capture["order_id"],
                            razorpay_payment_id=capture["payment_id"],
                            captured_amount=capture["amount"],
                            captured_currency=capture["currency"],
                            reason=(
                                "Razorpay confirmed a capture after the local "
                                f"payment entered {payment.status}. No subscription "
                                "resources were changed; support review is "
                                "required."
                            ),
                            preserve_payment_state=True,
                        )
                    )
                    return {
                        "result": "manual_review",
                        "recovery_reason": recovery.recovery_reason,
                    }

            elif payment.status != Payment.PaymentStatus.PENDING:
                if is_upgrade_payment:
                    recovery = (
                        SubscriptionUpgradeService
                        .record_unmatched_captured_payment(
                            payment=payment,
                            razorpay_order_id=capture["order_id"],
                            razorpay_payment_id=capture["payment_id"],
                            captured_amount=capture["amount"],
                            captured_currency=capture["currency"],
                            reason=(
                                "Razorpay confirmed capture, but the local "
                                f"payment was already {payment.status}. The "
                                "original upgrade cannot be safely matched "
                                "and requires support review."
                            ),
                        )
                    )
                    return {
                        "result": "manual_review",
                        "recovery_reason": recovery.recovery_reason,
                    }
                recovery = (
                    SubscriptionUpgradeService
                    .record_unmatched_captured_payment(
                        payment=payment,
                        razorpay_order_id=capture["order_id"],
                        razorpay_payment_id=capture["payment_id"],
                        captured_amount=capture["amount"],
                        captured_currency=capture["currency"],
                        reason=(
                            "Razorpay confirmed capture, but the local "
                            f"payment was already {payment.status}. No "
                            "subscription resources were changed; support "
                            "review is required."
                        ),
                        preserve_payment_state=True,
                    )
                )
                return {
                    "result": "manual_review",
                    "recovery_reason": recovery.recovery_reason,
                }

            elif (
                is_upgrade_payment
            ):
                upgrade = SubscriptionUpgradeRepository.get_for_payment(
                    payment.pk,
                    for_update=True,
                )
                if upgrade is None or subscription is None:
                    reason = (
                        "Razorpay confirmed capture, but the original "
                        "upgrade quote or source subscription is unavailable. "
                        "The payment is retained for support review; no "
                        "upgrade will be applied without validating its "
                        "original order and pricing information."
                    )
                    recovery = (
                        SubscriptionUpgradeService
                        .record_unmatched_captured_payment(
                            payment=payment,
                            razorpay_order_id=capture["order_id"],
                            razorpay_payment_id=capture["payment_id"],
                            captured_amount=capture["amount"],
                            captured_currency=capture["currency"],
                            reason=reason,
                        )
                    )
                    return {
                        "result": "manual_review",
                        "recovery_reason": recovery.recovery_reason,
                    }
                quote_matches_payment = (
                    upgrade is not None
                    and payment.subscription_id == upgrade.subscription_id
                    and payment.subscription_version
                    == upgrade.source_subscription_version
                    and payment.amount == upgrade.upgrade_amount
                    and (payment.currency or "").strip().upper()
                    == upgrade.target_plan_currency
                    and payment.razorpay_order_id == capture["order_id"]
                )
                if (
                    upgrade.status
                    != SubscriptionUpgrade.UpgradeStatus.PENDING
                    or not quote_matches_payment
                ):
                    reason = (
                        "Razorpay confirmed capture, but the original "
                        "upgrade attempt is not safely applicable. The "
                        "payment amount was validated against its stored "
                        "Payment row, but the upgrade quote/state does not "
                        "match; support review is required."
                    )
                    if upgrade.status not in (
                        SubscriptionUpgrade.UpgradeStatus.APPLIED,
                        SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW,
                    ):
                        SubscriptionUpgradeService.mark_manual_review(
                            upgrade,
                            reason,
                        )
                    recovery = (
                        SubscriptionUpgradeService
                        .record_unmatched_captured_payment(
                            payment=payment,
                            razorpay_order_id=capture["order_id"],
                            razorpay_payment_id=capture["payment_id"],
                            captured_amount=capture["amount"],
                            captured_currency=capture["currency"],
                            reason=reason,
                        )
                    )
                    return {
                        "result": "manual_review",
                        "recovery_reason": recovery.recovery_reason,
                    }
                payment, upgrade, _ = (
                    SubscriptionPaymentService
                    .record_captured_upgrade_payment(
                        payment=payment,
                        subscription=subscription,
                        upgrade=upgrade,
                        razorpay_order_id=capture["order_id"],
                        razorpay_payment_id=capture["payment_id"],
                    )
                )
                upgrade_id_to_apply = upgrade.pk
            elif is_downgrade_payment:
                downgrade = (
                    SubscriptionDowngradeRepository.get_for_payment(
                        payment.pk,
                        for_update=True,
                    )
                )
                quote_matches_payment = (
                    downgrade is not None
                    and payment.subscription_id == downgrade.subscription_id
                    and payment.subscription_version
                    == downgrade.source_subscription_version
                    and payment.amount == downgrade.target_plan_price
                    and (payment.currency or "").strip().upper()
                    == downgrade.target_plan_currency
                    and downgrade.payment_id == payment.pk
                    and payment.razorpay_order_id == capture["order_id"]
                )
                if (
                    downgrade is None
                    or downgrade.status
                    != SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING
                    or not quote_matches_payment
                ):
                    reason = (
                        "Razorpay confirmed capture, but the original "
                        "downgrade payment attempt is not safely applicable. "
                        "The payment was retained for support reconciliation."
                    )
                    if downgrade is not None:
                        SubscriptionDowngradeService._mark_manual_review(
                            downgrade,
                            reason,
                        )
                    return {
                        "result": "manual_review",
                        "recovery_reason": reason,
                    }
                _, downgrade, _ = (
                    SubscriptionPaymentService
                    .record_captured_downgrade_payment(
                        payment=payment,
                        subscription=subscription,
                        downgrade=downgrade,
                        razorpay_order_id=capture["order_id"],
                        razorpay_payment_id=capture["payment_id"],
                        captured_at=capture["captured_at"],
                    )
                )
                downgrade_id_to_schedule = downgrade.pk
            else:
                renewal = SubscriptionRenewal.objects.filter(
                    payment_id=payment.pk,
                    subscription_id=subscription.pk,
                ).first()
                if renewal is not None:
                    _, _, processed = (
                        SubscriptionRenewalService.finalize_captured_renewal(
                            payment=payment,
                            subscription=subscription,
                            razorpay_order_id=capture["order_id"],
                            razorpay_payment_id=capture["payment_id"],
                            captured_at=capture["captured_at"],
                        )
                    )
                else:
                    _, _, processed = (
                        SubscriptionPaymentService.finalize_captured_payment(
                            payment=payment,
                            subscription=subscription,
                            razorpay_order_id=capture["order_id"],
                            razorpay_payment_id=capture["payment_id"],
                        )
                    )
                return {
                    "result": "processed" if processed else "duplicate",
                }

        if downgrade_id_to_schedule is not None:
            downgrade = (
                SubscriptionDowngradeService.schedule_captured_downgrade(
                    downgrade_id_to_schedule
                )
            )
            if (
                downgrade is not None
                and downgrade.status
                == SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW
            ):
                return {
                    "result": "manual_review",
                    "recovery_reason": downgrade.resolution_reason,
                }
            return {"result": "processed"}

        try:
            upgrade = SubscriptionUpgradeService.apply_captured_upgrade(
                upgrade_id_to_apply
            )
        except SubscriptionUpgradeApplicationPending:
            logger.warning(
                "Captured subscription upgrade %s is awaiting reconciliation.",
                upgrade_id_to_apply,
            )
            return {
                "result": "captured_pending",
                "recovery_reason": (
                    "Payment is captured and retained. The upgrade remains "
                    "eligible for reconciliation."
                ),
            }
        if upgrade.status == SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW:
            return {
                "result": "manual_review",
                "recovery_reason": upgrade.recovery_reason,
            }
        if upgrade.status == SubscriptionUpgrade.UpgradeStatus.CAPTURED:
            return {
                "result": "captured_pending",
                "recovery_reason": upgrade.recovery_reason,
            }
        return {"result": "processed"}
