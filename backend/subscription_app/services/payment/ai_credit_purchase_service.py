from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from company_app.models import Company
from subscription_app.models import (
    AICreditPack,
    AICreditTransaction,
    AICreditWallet,
    Payment,
)
from subscription_app.services.payment.subscription_payment_service import (
    SubscriptionPaymentService,
)


class AICreditPurchaseReviewRequired(ValidationError):
    pass


class AICreditPurchaseService:
    @staticmethod
    def get_available_packs():
        return AICreditPack.objects.filter(
            is_active=True,
            price__isnull=False,
            price__gt=0,
            credits__gt=0,
        ).order_by("credits", "pk")

    @staticmethod
    def get_purchase_options(company):
        wallet = (
            AICreditWallet.objects.filter(company=company)
            .only(
                "monthly_credits_remaining",
                "purchased_credits_remaining",
            )
            .first()
        )
        monthly_remaining = (
            wallet.monthly_credits_remaining if wallet is not None else 0
        )
        purchased_remaining = (
            wallet.purchased_credits_remaining if wallet is not None else 0
        )
        return {
            "packages": AICreditPurchaseService.get_available_packs(),
            "monthly_ai_credits_remaining": monthly_remaining,
            "purchased_ai_credits_remaining": purchased_remaining,
            "total_ai_credits_remaining": (
                monthly_remaining + purchased_remaining
            ),
        }

    @staticmethod
    def get_wallet_for_company(company):
        wallet, _ = AICreditWallet.objects.get_or_create(company=company)
        return wallet

    @staticmethod
    def payment_verification_payload(payment, wallet):
        return {
            "payment_id": payment.pk,
            "razorpay_order_id": payment.razorpay_order_id,
            "razorpay_payment_id": payment.razorpay_payment_id,
            "payment_status": payment.status,
            "subscription_id": None,
            "subscription_status": None,
            "upgrade_status": None,
            "downgrade_status": None,
            "ai_credit_pack_name": payment.ai_credit_pack_name_snapshot,
            "ai_credit_credits": payment.ai_credit_credits_snapshot,
            "purchased_credits_remaining": (
                wallet.purchased_credits_remaining
            ),
            "total_ai_credits_remaining": wallet.total_available_credits,
        }

    @staticmethod
    @transaction.atomic
    def finalize_captured_payment(
        payment,
        company,
        razorpay_order_id,
        razorpay_payment_id,
        captured_amount,
        captured_currency,
        captured_at=None,
    ):
        locked_company = Company.objects.select_for_update().get(
            pk=company.pk
        )
        locked_payment = (
            Payment.objects.select_for_update()
            .filter(
                pk=payment.pk,
                company_id=locked_company.pk,
                payment_type=Payment.PaymentType.AI_CREDIT_PACK,
            )
            .first()
        )
        if locked_payment is None:
            raise AICreditPurchaseReviewRequired(
                "The AI credit purchase does not belong to this company."
            )

        expected_credits = locked_payment.ai_credit_credits_snapshot
        if (
            locked_payment.ai_credit_pack_id is None
            or not locked_payment.ai_credit_pack_name_snapshot
            or expected_credits is None
            or expected_credits <= 0
            or locked_payment.amount is None
            or locked_payment.amount <= 0
            or not (locked_payment.currency or "").strip()
            or locked_payment.razorpay_order_id != razorpay_order_id
        ):
            raise AICreditPurchaseReviewRequired(
                "The AI credit purchase details do not match its stored "
                "package."
            )

        try:
            expected_amount, expected_currency = (
                SubscriptionPaymentService.get_minor_amount(
                    amount=locked_payment.amount,
                    currency=locked_payment.currency,
                    field_name="ai_credit_pack",
                )
            )
        except ValidationError as error:
            raise AICreditPurchaseReviewRequired(
                "The stored AI credit purchase amount is invalid."
            ) from error

        if (
            captured_amount != expected_amount
            or (captured_currency or "").strip().upper()
            != expected_currency
        ):
            raise AICreditPurchaseReviewRequired(
                "The captured amount or currency does not match the "
                "AI credit purchase."
            )

        idempotency_key = f"ai-credit-purchase-{locked_payment.pk}"
        existing_transaction = (
            AICreditTransaction.objects.select_for_update()
            .filter(idempotency_key=idempotency_key)
            .first()
        )
        if locked_payment.status == Payment.PaymentStatus.SUCCESS:
            if locked_payment.razorpay_payment_id != razorpay_payment_id:
                raise AICreditPurchaseReviewRequired(
                    "This purchase was already completed with another "
                    "payment."
                )
            if (
                existing_transaction is None
                or existing_transaction.payment_id != locked_payment.pk
                or existing_transaction.company_id != locked_company.pk
                or existing_transaction.transaction_type
                != AICreditTransaction.TransactionType.CREDIT
                or existing_transaction.credit_source
                != AICreditTransaction.CreditSource.PURCHASED
                or existing_transaction.amount != expected_credits
            ):
                raise AICreditPurchaseReviewRequired(
                    "The completed purchase is missing its matching credit "
                    "ledger entry."
                )
            return {"result": "duplicate", "payment": locked_payment}

        if (
            locked_payment.status != Payment.PaymentStatus.PENDING
            or locked_payment.razorpay_payment_id is not None
            or existing_transaction is not None
        ):
            raise AICreditPurchaseReviewRequired(
                "The AI credit purchase is not in a grantable state."
            )

        wallet = (
            AICreditWallet.objects.select_for_update()
            .filter(company=locked_company)
            .first()
        )
        if wallet is None:
            wallet = AICreditWallet.objects.create(company=locked_company)

        AICreditTransaction.objects.create(
            company=locked_company,
            transaction_type=AICreditTransaction.TransactionType.CREDIT,
            credit_source=AICreditTransaction.CreditSource.PURCHASED,
            amount=expected_credits,
            description=(
                f"Purchased {expected_credits} AI credits "
                f"({locked_payment.ai_credit_pack_name_snapshot})"
            ),
            payment=locked_payment,
            idempotency_key=idempotency_key,
        )
        wallet.purchased_credits_remaining += expected_credits
        wallet.save(
            update_fields=[
                "purchased_credits_remaining",
                "updated_at",
            ]
        )
        locked_payment.status = Payment.PaymentStatus.SUCCESS
        locked_payment.razorpay_payment_id = razorpay_payment_id
        locked_payment.paid_at = captured_at or timezone.now()
        locked_payment.failure_reason = ""
        locked_payment.save(
            update_fields=[
                "status",
                "razorpay_payment_id",
                "paid_at",
                "failure_reason",
                "updated_at",
            ]
        )
        return {"result": "processed", "payment": locked_payment}
