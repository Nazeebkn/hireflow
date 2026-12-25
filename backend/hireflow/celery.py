
import os

from celery import Celery
from celery.schedules import crontab

os.environ.setdefault(
    "DJANGO_SETTINGS_MODULE",
    "hireflow.settings",
)

app = Celery("hireflow")

app.config_from_object(
    "django.conf:settings",
    namespace="CELERY",
)

app.autodiscover_tasks()

app.conf.imports = (
    "candidate_app.services.ai.ai_interview_task",
    "company_app.tasks",
    "subscription_app.tasks",
)

app.conf.beat_schedule = {
    "check-hr-interview-no-shows-every-minute": {
        "task": "company_app.tasks.process_hr_interview_no_shows",
        "schedule": crontab(minute="*"),
    },
    "recover-offer-email-deliveries-every-minute": {
        "task": "company_app.tasks.recover_offer_email_deliveries",
        "schedule": crontab(minute="*"),
    },
    "expire-due-subscriptions-every-minute": {
        "task": "subscription_app.tasks.expire_due_subscriptions",
        "schedule": crontab(minute="*"),
    },
    "process-subscription-expiry-job-closure-emails-every-minute": {
        "task": (
            "subscription_app.tasks."
            "process_subscription_expiry_job_closure_emails"
        ),
        "schedule": crontab(minute="*"),
    },
    "process-subscription-expiry-notifications-every-minute": {
        "task": (
            "subscription_app.tasks."
            "process_subscription_expiry_notifications"
        ),
        "schedule": crontab(minute="*"),
    },
    "retry-captured-subscription-upgrades-every-minute": {
        "task": "subscription_app.tasks.retry_captured_subscription_upgrades",
        "schedule": crontab(minute="*"),
    },
    "process-subscription-billing-period-rollovers-every-minute": {
        "task": (
            "subscription_app.tasks."
            "process_subscription_billing_period_rollovers"
        ),
        "schedule": crontab(minute="*"),
    },
    "process-subscription-downgrades-every-minute": {
        "task": "subscription_app.tasks.process_subscription_downgrades",
        "schedule": crontab(minute="*"),
    },
}
