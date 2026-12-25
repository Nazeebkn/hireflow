from django.db import models

from subscription_app.models import (
    PaymentOrderCreationRecovery,
    SubscriptionInvoice,
    SubscriptionUpgradeRecovery,
)


class SubscriptionInvoiceRepository:

    @staticmethod
    def create_invoice(**values):
        return SubscriptionInvoice.objects.create(**values)

    @staticmethod
    def get_invoice_by_payment(payment_id):
        return SubscriptionInvoice.objects.filter(
            payment_id=payment_id
        ).first()

    @staticmethod
    def get_invoice_for_company_user(payment_id, user_id):
        return (
            SubscriptionInvoice.objects
            .select_related(
                "payment",
                "payment__subscription",
                "payment__subscription_renewal",
                "payment__subscription_upgrade",
                "payment__subscription_downgrade",
            )
            .filter(
                payment_id=payment_id,
                company__user_id=user_id,
                payment__company__user_id=user_id,
            )
            .first()
        )

    @staticmethod
    def get_invoice_for_admin(payment_id):
        return (
            SubscriptionInvoice.objects
            .select_related(
                "payment",
                "payment__subscription",
                "payment__subscription_renewal",
                "payment__subscription_upgrade",
                "payment__subscription_downgrade",
            )
            .filter(
                payment_id=payment_id,
                company_id=models.F("payment__company_id"),
            )
            .first()
        )

    @staticmethod
    def has_unresolved_recovery_for_payment(payment_id):
        return (
            PaymentOrderCreationRecovery.objects.filter(
                payment_id=payment_id,
                status=PaymentOrderCreationRecovery.RecoveryStatus.OPEN,
            ).exists()
            or SubscriptionUpgradeRecovery.objects.filter(
                payment_id=payment_id,
                status=SubscriptionUpgradeRecovery.RecoveryStatus.OPEN,
            ).exists()
        )

    @staticmethod
    def invoice_exists_for_payment(payment_id):
        return SubscriptionInvoice.objects.filter(
            payment_id=payment_id
        ).exists()
