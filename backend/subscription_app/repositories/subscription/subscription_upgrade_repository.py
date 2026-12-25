from django.db.models import Q

from subscription_app.models import (
    Payment,
    PaymentOrderCreationRecovery,
    SubscriptionUpgrade,
    SubscriptionUpgradeRecovery,
)


class SubscriptionUpgradeRepository:

    OPEN_STATUSES = (
        SubscriptionUpgrade.UpgradeStatus.PENDING,
        SubscriptionUpgrade.UpgradeStatus.CAPTURED,
        SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW,
    )

    @staticmethod
    def get_for_subscription(subscription_id, for_update=False):
        upgrades = SubscriptionUpgrade.objects.filter(
            subscription_id=subscription_id,
            status__in=SubscriptionUpgradeRepository.OPEN_STATUSES,
        ).order_by("-created_at", "-id")
        if for_update:
            upgrades = upgrades.select_for_update()
        return upgrades.first()

    @staticmethod
    def get_for_company(company_id, for_update=False):
        upgrades = SubscriptionUpgrade.objects.filter(
            subscription__company_id=company_id,
            status__in=SubscriptionUpgradeRepository.OPEN_STATUSES,
        ).order_by("-created_at", "-id")
        if for_update:
            upgrades = upgrades.select_for_update()
        return upgrades.first()

    @staticmethod
    def get_open_upgrades_for_company(
        company_id,
        exclude_subscription_id=None,
        for_update=False,
    ):
        upgrades = SubscriptionUpgrade.objects.filter(
            subscription__company_id=company_id,
            status__in=SubscriptionUpgradeRepository.OPEN_STATUSES,
        ).select_related("payment")
        if exclude_subscription_id is not None:
            upgrades = upgrades.exclude(
                subscription_id=exclude_subscription_id
            )
        upgrades = upgrades.order_by("-created_at", "-id")
        if for_update:
            upgrades = upgrades.select_for_update()
        return list(upgrades)

    @staticmethod
    def get_by_id(upgrade_id, for_update=False):
        upgrades = SubscriptionUpgrade.objects.filter(pk=upgrade_id)
        if for_update:
            upgrades = upgrades.select_for_update()
        return upgrades.first()

    @staticmethod
    def get_for_payment(payment_id, for_update=False):
        upgrades = SubscriptionUpgrade.objects.filter(payment_id=payment_id)
        if for_update:
            upgrades = upgrades.select_for_update()
        return upgrades.first()

    @staticmethod
    def get_recovery_for_payment(payment_id, for_update=False):
        recoveries = SubscriptionUpgradeRecovery.objects.filter(
            payment_id=payment_id,
            status__in=(
                SubscriptionUpgradeRecovery.RecoveryStatus.OPEN,
                SubscriptionUpgradeRecovery.RecoveryStatus.RESOLVED,
            ),
        ).order_by("-created_at", "-id")
        if for_update:
            recoveries = recoveries.select_for_update()
        return recoveries.first()

    @staticmethod
    def get_recovery_for_capture(
        payment_id,
        razorpay_order_id,
        razorpay_payment_id,
        for_update=False,
    ):
        recoveries = SubscriptionUpgradeRecovery.objects.filter(
            payment_id=payment_id,
            razorpay_order_id=razorpay_order_id,
            razorpay_payment_id=razorpay_payment_id,
        )
        if for_update:
            recoveries = recoveries.select_for_update()
        return recoveries.first()

    @staticmethod
    def get_recovery_by_capture_key(capture_key, for_update=False):
        recoveries = SubscriptionUpgradeRecovery.objects.filter(
            capture_key=capture_key,
        )
        if for_update:
            recoveries = recoveries.select_for_update()
        return recoveries.first()

    @staticmethod
    def get_recovery_by_razorpay_payment_id(
        razorpay_payment_id,
        for_update=False,
    ):
        recoveries = SubscriptionUpgradeRecovery.objects.filter(
            razorpay_payment_id=razorpay_payment_id,
        )
        if for_update:
            recoveries = recoveries.select_for_update()
        return recoveries.first()

    @staticmethod
    def get_recovery_by_id_for_company(
        recovery_id,
        company_id,
        for_update=False,
    ):
        recoveries = SubscriptionUpgradeRecovery.objects.filter(
            pk=recovery_id,
            company_id=company_id,
            status__in=(
                SubscriptionUpgradeRecovery.RecoveryStatus.OPEN,
                SubscriptionUpgradeRecovery.RecoveryStatus.RESOLVED,
            ),
        )
        if for_update:
            recoveries = recoveries.select_for_update()
        return recoveries.first()

    @staticmethod
    def get_recovery_for_company(company_id, for_update=False):
        recoveries = SubscriptionUpgradeRecovery.objects.filter(
            company_id=company_id,
            status__in=(
                SubscriptionUpgradeRecovery.RecoveryStatus.OPEN,
                SubscriptionUpgradeRecovery.RecoveryStatus.RESOLVED,
            ),
        ).select_related("payment").order_by("-created_at", "-id")
        if for_update:
            recoveries = recoveries.select_for_update()
        return recoveries.first()

    @staticmethod
    def get_open_recoveries_for_company(company_id, for_update=False):
        recoveries = SubscriptionUpgradeRecovery.objects.filter(
            company_id=company_id,
            status__in=(
                SubscriptionUpgradeRecovery.RecoveryStatus.OPEN,
                SubscriptionUpgradeRecovery.RecoveryStatus.RESOLVED,
            ),
        ).select_related("payment").order_by("-created_at", "-id")
        if for_update:
            recoveries = recoveries.select_for_update()
        return list(recoveries)

    @staticmethod
    def get_captured_payments_needing_recovery_for_company(company_id):
        return (
            Payment.objects.filter(
                company_id=company_id,
                payment_type=Payment.PaymentType.SUBSCRIPTION_UPGRADE,
                status=Payment.PaymentStatus.SUCCESS,
                upgrade_recoveries__isnull=True,
            )
            .filter(
                Q(subscription_upgrade__isnull=True)
                | Q(razorpay_order_id__isnull=True)
                | Q(razorpay_order_id="")
                | Q(razorpay_payment_id__isnull=True)
                | Q(razorpay_payment_id="")
            )
            .order_by("paid_at", "pk")
        )

    @staticmethod
    def has_captured_payment_needing_recovery_for_company(company_id):
        return (
            SubscriptionUpgradeRepository
            .get_captured_payments_needing_recovery_for_company(company_id)
            .exists()
        )

    @staticmethod
    def create_recovery(**values):
        recovery, _ = SubscriptionUpgradeRecovery.objects.get_or_create(
            capture_key=values["capture_key"],
            defaults=values,
        )
        return recovery

    @staticmethod
    def get_open_order_creation_recovery_for_payment(
        payment_id,
        for_update=False,
    ):
        recoveries = PaymentOrderCreationRecovery.objects.filter(
            payment_id=payment_id,
            status=PaymentOrderCreationRecovery.RecoveryStatus.OPEN,
        ).order_by("-created_at", "-id")
        if for_update:
            recoveries = recoveries.select_for_update()
        return recoveries.first()

    @staticmethod
    def get_open_order_creation_recovery_for_company(
        company_id,
        for_update=False,
    ):
        recoveries = PaymentOrderCreationRecovery.objects.filter(
            company_id=company_id,
        ).filter(
            Q(status=PaymentOrderCreationRecovery.RecoveryStatus.OPEN)
            | (
                Q(status=PaymentOrderCreationRecovery.RecoveryStatus.RESOLVED)
                & ~Q(
                    resolution_decision__in=(
                        "NO_ORDER_CONFIRMED",
                        "ORDER_CONFIRMED",
                    )
                )
            )
        ).order_by("-created_at", "-id")
        if for_update:
            recoveries = recoveries.select_for_update()
        return recoveries.first()

    @staticmethod
    def get_retryable_captured_ids(now, limit, max_attempts):
        return list(
            SubscriptionUpgrade.objects.filter(
                status=SubscriptionUpgrade.UpgradeStatus.CAPTURED,
                recovery_attempt_count__lte=max_attempts,
            )
            .filter(
                Q(next_recovery_attempt_at__isnull=True)
                | Q(next_recovery_attempt_at__lte=now)
            )
            .filter(
                Q(recovery_lease_expires_at__isnull=True)
                | Q(recovery_lease_expires_at__lte=now)
            )
            .order_by("next_recovery_attempt_at", "created_at")
            .values_list("pk", flat=True)[:limit]
        )

    @staticmethod
    def get_captured_payment_ids_needing_recovery(limit):
        return list(
            Payment.objects.filter(
                payment_type=Payment.PaymentType.SUBSCRIPTION_UPGRADE,
                status=Payment.PaymentStatus.SUCCESS,
                upgrade_recoveries__isnull=True,
            )
            .filter(
                Q(subscription_upgrade__isnull=True)
                | Q(razorpay_order_id__isnull=True)
                | Q(razorpay_order_id="")
                | Q(razorpay_payment_id__isnull=True)
                | Q(razorpay_payment_id="")
            )
            .order_by("paid_at", "pk")
            .values_list("pk", flat=True)[:limit]
        )

    @staticmethod
    def get_stale_order_creation_payment_ids(cutoff, limit):
        return list(
            Payment.objects.filter(
                payment_type__in=(
                    Payment.PaymentType.SUBSCRIPTION,
                    Payment.PaymentType.SUBSCRIPTION_UPGRADE,
                ),
                status=Payment.PaymentStatus.PENDING,
                order_creation_status=Payment.OrderCreationStatus.IN_PROGRESS,
                order_creation_started_at__lte=cutoff,
            )
            .filter(
                Q(razorpay_order_id__isnull=True)
                | Q(razorpay_order_id="")
            )
            .order_by("order_creation_started_at", "pk")
            .values_list("pk", flat=True)[:limit]
        )

    @staticmethod
    def create_upgrade(**values):
        return SubscriptionUpgrade.objects.create(**values)

    @staticmethod
    def save_upgrade(upgrade, update_fields):
        upgrade.save(update_fields=update_fields)
        return upgrade
