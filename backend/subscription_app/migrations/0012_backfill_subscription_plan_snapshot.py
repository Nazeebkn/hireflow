
from django.db import migrations


def backfill_subscription_plan_snapshot(apps, schema_editor):
    Subscription = apps.get_model(
        "subscription_app",
        "Subscription"
    )

    db_alias = schema_editor.connection.alias

    batch = []

    subscriptions = (
        Subscription.objects.using(db_alias)
        .select_related("plan")
        .iterator(chunk_size=500)
    )

    for subscription in subscriptions:
        plan = subscription.plan

        subscription.plan_name = plan.name
        subscription.plan_price = plan.price
        subscription.plan_currency = plan.currency
        subscription.billing_interval = plan.billing_interval
        subscription.active_job_limit = plan.active_job_limit
        subscription.monthly_publication_limit = (
            plan.monthly_publication_limit
        )
        subscription.monthly_ai_credit_allowance = (
            plan.monthly_ai_credit_allowance
        )

        batch.append(subscription)

        if len(batch) >= 500:
            Subscription.objects.using(db_alias).bulk_update(
                batch,
                [
                    "plan_name",
                    "plan_price",
                    "plan_currency",
                    "billing_interval",
                    "active_job_limit",
                    "monthly_publication_limit",
                    "monthly_ai_credit_allowance",
                ],
                batch_size=500,
            )
            batch.clear()

    if batch:
        Subscription.objects.using(db_alias).bulk_update(
            batch,
            [
                "plan_name",
                "plan_price",
                "plan_currency",
                "billing_interval",
                "active_job_limit",
                "monthly_publication_limit",
                "monthly_ai_credit_allowance",
            ],
            batch_size=500,
        )


class Migration(migrations.Migration):

    dependencies = [
        ("subscription_app", "0011_subscription_active_job_limit_and_more"),
    ]

    operations = [
        migrations.RunPython(
            backfill_subscription_plan_snapshot,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
