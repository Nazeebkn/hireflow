from datetime import datetime, time, timedelta

from django.db.models import Count, Q
from django.db.models import DateTimeField
from django.db.models.functions import Coalesce
from django.utils import timezone

from subscription_app.models import (
    Payment,
    PaymentOrderCreationRecovery,
    SubscriptionUpgradeRecovery,
)


class AdminPaymentHistoryRepository:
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
        payment_date = Coalesce(
            "paid_at",
            "created_at",
            output_field=DateTimeField(),
        )
        queryset = (
            Payment.objects
            .select_related(
                "company",
                "subscription",
                "subscription__plan",
                "subscription_renewal__subscription",
                "subscription_upgrade__subscription",
                "subscription_downgrade__subscription",
                "invoice",
            )
            .annotate(history_date=payment_date)
            .order_by(payment_date.desc(), "-created_at", "-pk")
        )

        if search:
            search = search.strip()
            if search:
                search_filter = (
                    Q(company__company_name__icontains=search)
                    | Q(razorpay_order_id__icontains=search)
                    | Q(razorpay_payment_id__icontains=search)
                )
                payment_id_search = search[1:] if search.startswith("#") else search
                if payment_id_search.isascii() and payment_id_search.isdecimal():
                    search_filter |= Q(pk=int(payment_id_search))
                queryset = queryset.filter(search_filter)

        if status:
            queryset = queryset.filter(status=status)
        if payment_type:
            queryset = queryset.filter(payment_type=payment_type)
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
        offset = (page - 1) * page_size
        payments = queryset[offset:offset + page_size]
        return payments, total_count, summary

    @staticmethod
    def get_unresolved_invoice_recovery_payment_ids(payment_ids):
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
