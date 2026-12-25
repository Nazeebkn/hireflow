from company_app.models import Company
from subscription_app.models import Payment


class SubscriptionPaymentRepository:

    @staticmethod
    def has_pending_subscription_payment_attempt(
        subscription_id,
        company_id,
    ):
        return Payment.objects.filter(
            subscription_id=subscription_id,
            company_id=company_id,
            payment_type=Payment.PaymentType.SUBSCRIPTION,
            status=Payment.PaymentStatus.PENDING,
        ).exists()

    @staticmethod
    def get_pending_subscription_payment_attempts(
        subscription_id,
        company_id,
        for_update=False,
    ):
        payments = Payment.objects.filter(
            subscription_id=subscription_id,
            company_id=company_id,
            payment_type=Payment.PaymentType.SUBSCRIPTION,
            status=Payment.PaymentStatus.PENDING,
        ).order_by("-created_at", "-id")
        if for_update:
            payments = payments.select_for_update()
        return payments

    @staticmethod
    def get_company_id_for_order(order_id):
        return (
            Payment.objects
            .filter(razorpay_order_id=order_id)
            .values_list("company_id", flat=True)
            .first()
        )

    @staticmethod
    def get_company_for_update(company_id):
        return (
            Company.objects
            .select_for_update()
            .filter(pk=company_id)
            .first()
        )

    @staticmethod
    def get_payment_for_update(order_id, company_id):
        return (
            Payment.objects
            .select_for_update()
            .filter(
                razorpay_order_id=order_id,
                company_id=company_id,
            )
            .first()
        )

    @staticmethod
    def save_payment(payment, update_fields):
        payment.save(update_fields=update_fields)
        return payment
