from celery import shared_task


@shared_task
def expire_due_subscriptions():
    from subscription_app.services.subscription.subscription_service import (
        SubscriptionService,
    )

    return SubscriptionService.expire_due_subscriptions()

@shared_task
def process_subscription_expiry_notifications():
    from subscription_app.services.subscription.subscription_service import (
        SubscriptionService,
    )

    return SubscriptionService.process_expiry_notifications()

@shared_task
def process_subscription_expiry_job_closure_emails():
    from subscription_app.services.subscription.subscription_service import (
        SubscriptionService,
    )

    return SubscriptionService.process_expiry_job_closure_emails()

@shared_task(acks_late=True, reject_on_worker_lost=True)
def retry_captured_subscription_upgrades():
    from subscription_app.services.subscription.subscription_upgrade_service import (
        SubscriptionUpgradeService,
    )

    return SubscriptionUpgradeService.retry_captured_upgrades(batch_size=50)


@shared_task
def process_subscription_billing_period_rollovers():
    from subscription_app.services.subscription.subscription_renewal_service import (
        SubscriptionRenewalService,
    )

    return (
        SubscriptionRenewalService
        .process_due_billing_period_rollovers()
    )


@shared_task(acks_late=True, reject_on_worker_lost=True)
def process_subscription_downgrades():
    from subscription_app.services.subscription.subscription_downgrade_service import (
        SubscriptionDowngradeService,
    )

    return SubscriptionDowngradeService.process_due_downgrades()
