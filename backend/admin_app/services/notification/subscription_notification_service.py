from admin_app.services.notification.notification_service import (
    AdminNotificationService,
)


ADMIN_SUBSCRIPTIONS_URL = "/admin/subscriptions/all-company-subscriptions"


class AdminSubscriptionNotificationType:
    PURCHASED = "SUBSCRIPTION_PURCHASED"
    UPDATED = "SUBSCRIPTION_UPDATED"
    CANCELLATION_SCHEDULED = "SUBSCRIPTION_CANCELLATION_SCHEDULED"
    UPGRADED = "SUBSCRIPTION_UPGRADED"
    DOWNGRADE_SCHEDULED = "SUBSCRIPTION_DOWNGRADE_SCHEDULED"


class AdminSubscriptionNotificationService:
    @staticmethod
    def _notify(notification_type, title, message):
        return AdminNotificationService.notify_admins(
            notification_type=notification_type,
            title=title,
            message=message,
            action_url=ADMIN_SUBSCRIPTIONS_URL,
        )

    @staticmethod
    def _company_name(subscription):
        return subscription.company.company_name

    @staticmethod
    def _amount(payment):
        return f"{payment.currency} {payment.amount}"

    @staticmethod
    def purchased(subscription, payment):
        plan_name = (
            payment.subscription_plan_name_snapshot
            or subscription.plan_name
        )
        billing_interval = (
            payment.subscription_billing_interval_snapshot
            or subscription.billing_interval
        )
        return AdminSubscriptionNotificationService._notify(
            AdminSubscriptionNotificationType.PURCHASED,
            "New Subscription Purchased",
            (
                f"{AdminSubscriptionNotificationService._company_name(subscription)} "
                f"purchased the {plan_name} ({billing_interval}) plan. "
                f"Payment of {AdminSubscriptionNotificationService._amount(payment)} "
                f"succeeded. Subscription #{subscription.pk}."
            ),
        )

    @staticmethod
    def updated(subscription, payment, renewal):
        plan_name = (
            payment.subscription_plan_name_snapshot
            or subscription.plan_name
        )
        return AdminSubscriptionNotificationService._notify(
            AdminSubscriptionNotificationType.UPDATED,
            "Subscription Updated",
            (
                f"{AdminSubscriptionNotificationService._company_name(subscription)} "
                f"renewed the {plan_name} subscription. Payment of "
                f"{AdminSubscriptionNotificationService._amount(payment)} "
                f"succeeded; the new period runs from "
                f"{renewal.period_start.date().isoformat()} to "
                f"{renewal.period_end.date().isoformat()}. "
                f"Subscription #{subscription.pk}."
            ),
        )

    @staticmethod
    def cancellation_scheduled(subscription):
        plan_name = subscription.plan_name or subscription.plan.name
        effective_date = (
            subscription.end_date.date().isoformat()
            if subscription.end_date is not None
            else "the current period end"
        )
        return AdminSubscriptionNotificationService._notify(
            AdminSubscriptionNotificationType.CANCELLATION_SCHEDULED,
            "Subscription Cancellation Scheduled",
            (
                f"{AdminSubscriptionNotificationService._company_name(subscription)} "
                f"scheduled cancellation of the {plan_name} subscription "
                f"for {effective_date}. Subscription #{subscription.pk}."
            ),
        )

    @staticmethod
    def upgraded(subscription, payment, upgrade):
        return AdminSubscriptionNotificationService._notify(
            AdminSubscriptionNotificationType.UPGRADED,
            "Subscription Upgraded",
            (
                f"{AdminSubscriptionNotificationService._company_name(subscription)} "
                f"upgraded from {upgrade.source_plan_name} to "
                f"{upgrade.target_plan_name}. Payment of "
                f"{AdminSubscriptionNotificationService._amount(payment)} "
                f"succeeded. Subscription #{subscription.pk}."
            ),
        )

    @staticmethod
    def downgrade_scheduled(subscription, payment, downgrade):
        return AdminSubscriptionNotificationService._notify(
            AdminSubscriptionNotificationType.DOWNGRADE_SCHEDULED,
            "Subscription Downgrade Scheduled",
            (
                f"{AdminSubscriptionNotificationService._company_name(subscription)} "
                f"paid to downgrade from {downgrade.source_plan_name} to "
                f"{downgrade.target_plan_name}. Payment of "
                f"{AdminSubscriptionNotificationService._amount(payment)} "
                f"succeeded; the change takes effect on "
                f"{downgrade.effective_at.date().isoformat()}. "
                f"Subscription #{subscription.pk}."
            ),
        )
