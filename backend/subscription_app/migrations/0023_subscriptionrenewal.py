import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("subscription_app", "0022_payment_capture_and_recovery_safeguards"),
    ]

    operations = [
        migrations.CreateModel(
            name="SubscriptionRenewal",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("period_start", models.DateTimeField(blank=True, null=True)),
                ("period_end", models.DateTimeField(blank=True, null=True)),
                ("applied_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "payment",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="subscription_renewal",
                        to="subscription_app.payment",
                    ),
                ),
                (
                    "subscription",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="renewals",
                        to="subscription_app.subscription",
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=(
                            models.Q(
                                ("period_start__isnull", True),
                                ("period_end__isnull", True),
                            )
                            | models.Q(
                                ("period_start__isnull", False),
                                ("period_end__gt", models.F("period_start")),
                            )
                        ),
                        name="subscription_renewal_period_valid",
                    )
                ],
            },
        ),
    ]
