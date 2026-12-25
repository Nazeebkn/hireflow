from datetime import datetime, time, timedelta

from django.db.models import Count, DateTimeField, Q
from django.db.models.functions import Coalesce
from django.utils import timezone
from company_app.models import Company
from subscription_app.models import (
    Payment,
    PaymentOrderCreationRecovery,
    SubscriptionUpgradeRecovery,
)


class CompanySubscriptionPaymentRepository:

    @staticmethod
    def get_company_for_user(user_id):
        return Company.objects.filter(user_id=user_id).first()

    @staticmethod
    def get_company_for_user_for_update(user_id):
        return (
            Company.objects
            .select_for_update()
            .filter(user_id=user_id)
            .first()
        )

    @staticmethod
    def get_payment_by_order_for_company(order_id, company_id):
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
    def find_reusable_pending_order(
        company_id,
        subscription_id,
        subscription_version,
        amount,
        currency,
    ):
        return (
            Payment.objects
            .select_for_update()
            .filter(
                company_id=company_id,
                subscription_id=subscription_id,
                subscription_version=subscription_version,
                payment_type=Payment.PaymentType.SUBSCRIPTION,
                amount=amount,
                currency=currency,
                status=Payment.PaymentStatus.PENDING,
            )
            .exclude(razorpay_order_id__isnull=True)
            .exclude(razorpay_order_id="")
            .order_by("-created_at", "-id")
            .first()
        )

    @staticmethod
    def create_pending_payment(
        company_id,
        subscription_id,
        subscription_version,
        amount,
        currency,
        razorpay_order_id,
        payment_type=Payment.PaymentType.SUBSCRIPTION,
        subscription_transaction_kind=None,
        subscription_plan_name_snapshot=None,
        subscription_billing_interval_snapshot=None,
    ):
        order_creation_status = Payment.OrderCreationStatus.NOT_APPLICABLE
        if payment_type in (
            Payment.PaymentType.SUBSCRIPTION,
            Payment.PaymentType.SUBSCRIPTION_UPGRADE,
        ):
            order_creation_status = (
                Payment.OrderCreationStatus.CREATED
                if razorpay_order_id
                else Payment.OrderCreationStatus.RESERVED
            )
        return Payment.objects.create(
            company_id=company_id,
            subscription_id=subscription_id,
            subscription_version=subscription_version,
            payment_type=payment_type,
            amount=amount,
            currency=currency,
            status=Payment.PaymentStatus.PENDING,
            razorpay_order_id=razorpay_order_id,
            order_creation_status=order_creation_status,
            subscription_transaction_kind=subscription_transaction_kind,
            subscription_plan_name_snapshot=(
                subscription_plan_name_snapshot
            ),
            subscription_billing_interval_snapshot=(
                subscription_billing_interval_snapshot
            ),
        )

    @staticmethod
    def save_payment(payment, update_fields):
        payment.save(update_fields=update_fields)
        return payment

    @staticmethod
    def get_payment_history_for_company(
        company_id,
        limit,
        offset,
        search=None,
        status=None,
        transaction_type=None,
        start_date=None,
        end_date=None,
    ):
        payment_date = Coalesce(
            "paid_at",
            "created_at",
            output_field=DateTimeField(),
        )
        queryset = (
            Payment.objects
            .filter(company_id=company_id)
            .select_related(
                "invoice",
                "subscription",
                "subscription_renewal__subscription",
                "subscription_upgrade__subscription",
                "subscription_downgrade__subscription",
            )
            .annotate(history_date=payment_date)
            .order_by(
                "-history_date",
                "-created_at",
                "-pk",
            )
        )

        if search:
            search = search.strip()
            if search:
                search_filter = (
                    Q(razorpay_order_id__icontains=search)
                    | Q(razorpay_payment_id__icontains=search)
                )
                payment_id_search = (
                    search[1:] if search.startswith("#") else search
                )
                if (
                    payment_id_search.isascii()
                    and payment_id_search.isdecimal()
                    and len(payment_id_search) <= 19
                ):
                    payment_id = int(payment_id_search)
                    if payment_id <= 9_223_372_036_854_775_807:
                        search_filter |= Q(pk=payment_id)
                queryset = queryset.filter(search_filter)

        if status:
            queryset = queryset.filter(status=status)
        if transaction_type == "NEW_SUBSCRIPTION":
            queryset = queryset.filter(
                payment_type=Payment.PaymentType.SUBSCRIPTION,
                subscription__isnull=False,
                subscription_renewal__isnull=True,
            )
        elif transaction_type == "RENEWAL":
            queryset = queryset.filter(
                payment_type=Payment.PaymentType.SUBSCRIPTION,
                subscription_renewal__isnull=False,
            )
        elif transaction_type == "UPGRADE":
            queryset = queryset.filter(
                payment_type=Payment.PaymentType.SUBSCRIPTION_UPGRADE,
            )
        elif transaction_type == "DOWNGRADE":
            queryset = queryset.filter(
                payment_type=Payment.PaymentType.SUBSCRIPTION_DOWNGRADE,
            )
        elif transaction_type == "AI_CREDIT_PACK":
            queryset = queryset.filter(
                payment_type=Payment.PaymentType.AI_CREDIT_PACK,
            )

        current_timezone = timezone.get_current_timezone()
        if start_date:
            start_at = timezone.make_aware(
                datetime.combine(start_date, time.min),
                current_timezone,
            )
            queryset = queryset.filter(history_date__gte=start_at)
        if end_date:
            day_after_end = end_date + timedelta(days=1)
            end_at = timezone.make_aware(
                datetime.combine(day_after_end, time.min),
                current_timezone,
            )
            queryset = queryset.filter(history_date__lt=end_at)

        today = timezone.localdate()
        today_start = timezone.make_aware(
            datetime.combine(today, time.min),
            current_timezone,
        )
        tomorrow_start = timezone.make_aware(
            datetime.combine(today + timedelta(days=1), time.min),
            current_timezone,
        )
        summary = queryset.aggregate(
            today_transactions=Count(
                "pk",
                filter=Q(
                    created_at__gte=today_start,
                    created_at__lt=tomorrow_start,
                ),
            ),
            total_transactions=Count("pk"),
            successful_payments=Count(
                "pk",
                filter=Q(status=Payment.PaymentStatus.SUCCESS),
            ),
            pending_failed_payments=Count(
                "pk",
                filter=Q(
                    status__in=[
                        Payment.PaymentStatus.PENDING,
                        Payment.PaymentStatus.FAILED,
                    ]
                ),
            ),
        )
        total_count = summary["total_transactions"]
        payments = queryset[
            offset:offset + limit
        ]
        return payments, total_count, summary

    @staticmethod
    def get_unresolved_invoice_recovery_payment_ids(
        payment_ids,
    ):
        if not payment_ids:
            return set()

        order_recovery_ids = set(
            PaymentOrderCreationRecovery.objects.filter(
                payment_id__in=payment_ids,
                status=PaymentOrderCreationRecovery.RecoveryStatus.OPEN,
            ).values_list("payment_id", flat=True)
        )
        upgrade_recovery_ids = set(
            SubscriptionUpgradeRecovery.objects.filter(
                payment_id__in=payment_ids,
                status=SubscriptionUpgradeRecovery.RecoveryStatus.OPEN,
            ).values_list("payment_id", flat=True)
        )
        return order_recovery_ids | upgrade_recovery_ids
