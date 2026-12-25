from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("company_app", "0001_initial"),
        (
            "subscription_app",
            "0019_remove_subscriptionupgrade_unique_open_subscription_upgrade_and_more",
        ),
    ]

    operations = [
        migrations.AddField(
            model_name="subscriptionupgrade",
            name="recovery_attempt_count",
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="subscriptionupgrade",
            name="last_recovery_attempt_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="subscriptionupgrade",
            name="next_recovery_attempt_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.CreateModel(
            name="SubscriptionUpgradeRecovery",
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
                ("razorpay_order_id", models.CharField(max_length=100)),
                ("razorpay_payment_id", models.CharField(max_length=100, unique=True)),
                (
                    "captured_amount_minor",
                    models.PositiveBigIntegerField(blank=True, null=True),
                ),
                ("captured_currency", models.CharField(max_length=3)),
                (
                    "status",
                    models.CharField(
                        choices=[("OPEN", "Open"), ("RESOLVED", "Resolved")],
                        default="OPEN",
                        max_length=10,
                    ),
                ),
                ("recovery_reason", models.TextField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "company",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="subscription_upgrade_recoveries",
                        to="company_app.company",
                    ),
                ),
                (
                    "payment",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="upgrade_recoveries",
                        to="subscription_app.payment",
                    ),
                ),
                (
                    "subscription",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="upgrade_recoveries",
                        to="subscription_app.subscription",
                    ),
                ),
            ],
            options={
                "indexes": [
                    models.Index(
                        fields=["company", "status"],
                        name="subupg_rec_company_status",
                    ),
                ],
            },
        ),
    ]
