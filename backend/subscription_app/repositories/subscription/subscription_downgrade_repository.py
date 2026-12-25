from django.db.models import Q

from subscription_app.models import Payment, SubscriptionDowngrade


class SubscriptionDowngradeRepository:

    @staticmethod
    def get_pending_for_subscription(subscription_id, for_update=False):
        downgrades = SubscriptionDowngrade.objects.filter(
            subscription_id=subscription_id,
            status__in=[
                SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING,
                SubscriptionDowngrade.DowngradeStatus.CAPTURED,
                SubscriptionDowngrade.DowngradeStatus.PENDING,
                SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW,
            ],
        ).order_by("-created_at", "-id")
        if for_update:
            downgrades = downgrades.select_for_update()
        return downgrades.first()

    @staticmethod
    def get_open_for_company(company_id):
        return (
            SubscriptionDowngrade.objects
            .select_related("payment", "subscription")
            .filter(
                subscription__company_id=company_id,
                status__in=[
                    SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING,
                    SubscriptionDowngrade.DowngradeStatus.CAPTURED,
                    SubscriptionDowngrade.DowngradeStatus.PENDING,
                    SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW,
                ],
            )
            .order_by("-created_at", "-id")
            .first()
        )

    @staticmethod
    def get_due_for_subscription(subscription_id, current_time):
        return (
            SubscriptionDowngrade.objects
            .filter(
                subscription_id=subscription_id,
                status=SubscriptionDowngrade.DowngradeStatus.PENDING,
                effective_at__lte=current_time,
            )
            .order_by("-created_at", "-id")
            .first()
        )

    @staticmethod
    def get_latest_for_subscription(subscription_id):
        return (
            SubscriptionDowngrade.objects
            .filter(subscription_id=subscription_id)
            .order_by("-created_at", "-id")
            .first()
        )

    @staticmethod
    def get_by_id(downgrade_id, for_update=False):
        downgrades = SubscriptionDowngrade.objects.filter(pk=downgrade_id)
        if for_update:
            downgrades = downgrades.select_for_update()
        return downgrades.first()

    @staticmethod
    def get_for_payment(payment_id, for_update=False):
        downgrades = SubscriptionDowngrade.objects.filter(
            payment_id=payment_id
        )
        if for_update:
            downgrades = downgrades.select_for_update()
        return downgrades.first()

    @staticmethod
    def get_linked_payment(downgrade, for_update=False):
        if downgrade.payment_id is None:
            return None
        payments = Payment.objects.filter(pk=downgrade.payment_id)
        if for_update:
            payments = payments.select_for_update()
        return payments.first()

    @staticmethod
    def get_matching_payment_evidence(downgrade, for_update=False):
        payments = Payment.objects.filter(
            subscription_id=downgrade.subscription_id,
            payment_type=Payment.PaymentType.SUBSCRIPTION_DOWNGRADE,
        ).filter(
            Q(
                subscription_version=(
                    downgrade.source_subscription_version
                )
            )
            | Q(subscription_version__isnull=True)
        ).order_by("-created_at", "-pk")
        if for_update:
            payments = payments.select_for_update()
        return payments.first()

    @staticmethod
    def get_due_ids(current_time):
        return list(
            SubscriptionDowngrade.objects.filter(
                status=SubscriptionDowngrade.DowngradeStatus.PENDING,
                effective_at__lte=current_time,
            )
            .order_by("effective_at", "pk")
            .values_list("pk", flat=True)
        )

    @staticmethod
    def get_captured_ids(limit=50):
        return list(
            SubscriptionDowngrade.objects.filter(
                status=SubscriptionDowngrade.DowngradeStatus.CAPTURED,
            )
            .order_by("updated_at", "pk")
            .values_list("pk", flat=True)[:limit]
        )

    @staticmethod
    def create_downgrade(**values):
        return SubscriptionDowngrade.objects.create(**values)

    @staticmethod
    def save_downgrade(downgrade, update_fields):
        downgrade.save(update_fields=update_fields)
        return downgrade

    @staticmethod
    def cancel_pending_for_subscription(
        subscription_id,
        cancelled_by,
        cancelled_at,
        reason,
    ):
        downgrade = (
            SubscriptionDowngradeRepository.get_pending_for_subscription(
                subscription_id,
                for_update=True,
            )
        )
        if (
            downgrade is None
            or downgrade.status
            != SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING
            or downgrade.payment_id is None
            or downgrade.payment.status != Payment.PaymentStatus.PENDING
        ):
            return None

        downgrade.status = SubscriptionDowngrade.DowngradeStatus.CANCELLED
        downgrade.cancelled_by = cancelled_by
        downgrade.cancelled_at = cancelled_at
        downgrade.resolution_reason = reason
        downgrade.payment.status = Payment.PaymentStatus.FAILED
        downgrade.payment.failure_reason = (
            "Downgrade payment attempt cancelled before verification."
        )
        downgrade.payment.save(
            update_fields=["status", "failure_reason", "updated_at"]
        )
        return SubscriptionDowngradeRepository.save_downgrade(
            downgrade,
            update_fields=[
                "status",
                "cancelled_by",
                "cancelled_at",
                "resolution_reason",
                "updated_at",
            ],
        )
