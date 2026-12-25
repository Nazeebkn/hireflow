from admin_app.repositories.admin.payment_history_repository import (
    AdminPaymentHistoryRepository,
)
from subscription_app.models import Payment
from subscription_app.services.payment.subscription_invoice_service import (
    SubscriptionInvoiceService,
)


class AdminPaymentHistoryService:
    @staticmethod
    def get_payment_history(
        search=None,
        status=None,
        payment_type=None,
        transaction_type=None,
        start_date=None,
        end_date=None,
        page=1,
        page_size=20,
    ):
        payments, total_count, summary = (
            AdminPaymentHistoryRepository.get_payment_history(
                search=search,
                status=status,
                payment_type=payment_type,
                transaction_type=transaction_type,
                start_date=start_date,
                end_date=end_date,
                page=page,
                page_size=page_size,
            )
        )
        unresolved_invoice_recovery_ids = (
            AdminPaymentHistoryRepository
            .get_unresolved_invoice_recovery_payment_ids(
                [payment.pk for payment in payments],
            )
        )
        transactions = []

        for payment in payments:
            transaction_category = None
            plan_name = None
            billing_interval = None
            source_plan_name = None
            target_plan_name = None

            if payment.payment_type == Payment.PaymentType.SUBSCRIPTION:
                renewal = getattr(payment, "subscription_renewal", None)
                subscription = (
                    renewal.subscription
                    if renewal is not None
                    else payment.subscription
                )
                if subscription is not None:
                    transaction_category = (
                        "RENEWAL" if renewal is not None else "NEW_SUBSCRIPTION"
                    )
                if (
                    subscription is not None
                    and payment.subscription_version is not None
                    and payment.subscription_version == subscription.selection_version
                ):
                    plan_name = (
                        subscription.plan_name
                        or payment.subscription_plan_name_snapshot
                        or None
                    )
                    billing_interval = (
                        subscription.billing_interval
                        or payment.subscription_billing_interval_snapshot
                        or None
                    )
                else:
                    plan_name = payment.subscription_plan_name_snapshot or None
                    billing_interval = payment.subscription_billing_interval_snapshot or None
            elif payment.payment_type == Payment.PaymentType.SUBSCRIPTION_UPGRADE:
                transaction_category = "UPGRADE"
                upgrade = getattr(payment, "subscription_upgrade", None)
                if upgrade is not None:
                    source_plan_name = upgrade.source_plan_name or None
                    target_plan_name = upgrade.target_plan_name or None
                    plan_name = target_plan_name
                    billing_interval = upgrade.target_billing_interval or None
            elif payment.payment_type == Payment.PaymentType.SUBSCRIPTION_DOWNGRADE:
                transaction_category = "DOWNGRADE"
                downgrade = getattr(payment, "subscription_downgrade", None)
                if downgrade is not None:
                    source_plan_name = downgrade.source_plan_name or None
                    target_plan_name = downgrade.target_plan_name or None
                    plan_name = target_plan_name
                    billing_interval = downgrade.target_billing_interval or None
            elif payment.payment_type == Payment.PaymentType.AI_CREDIT_PACK:
                transaction_category = "AI_CREDIT_PACK"
                plan_name = None

            transactions.append({
                "company_id": payment.company_id,
                "company_name": payment.company.company_name,
                "payment_id": payment.pk,
                "payment_date": payment.paid_at or payment.created_at,
                "payment_type": payment.payment_type,
                "transaction_category": transaction_category,
                "plan_name": plan_name,
                "billing_interval": billing_interval,
                "source_plan_name": source_plan_name,
                "target_plan_name": target_plan_name,
                "amount": payment.amount,
                "currency": payment.currency,
                "status": payment.status,
                "razorpay_order_id": payment.razorpay_order_id or None,
                "razorpay_payment_id": payment.razorpay_payment_id or None,
                "invoice_available": (
                    SubscriptionInvoiceService.is_invoice_available(
                        payment,
                        company_id=payment.company_id,
                        has_unresolved_recovery=(
                            payment.pk in unresolved_invoice_recovery_ids
                        ),
                    )
                ),
                "ai_credit_pack_name": (
                    payment.ai_credit_pack_name_snapshot
                    if payment.payment_type
                    == Payment.PaymentType.AI_CREDIT_PACK
                    else None
                ),
                "ai_credit_credits": (
                    payment.ai_credit_credits_snapshot
                    if payment.payment_type
                    == Payment.PaymentType.AI_CREDIT_PACK
                    else None
                ),
            })

        total_pages = (
            (total_count + page_size - 1) // page_size
            if total_count
            else 0
        )
        return {
            "transactions": transactions,
            "total_count": total_count,
            "current_page": page,
            "page_size": page_size,
            "total_pages": total_pages,
            "summary": summary,
        }
