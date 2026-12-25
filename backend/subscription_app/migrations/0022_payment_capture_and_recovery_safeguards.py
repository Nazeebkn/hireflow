import hashlib

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def backfill_capture_keys(apps, schema_editor):
    Recovery = apps.get_model(
        "subscription_app",
        "SubscriptionUpgradeRecovery",
    )
    database = schema_editor.connection.alias
    for recovery in Recovery.objects.using(database).filter(
        capture_key__isnull=True
    ).iterator():
        payment_id = (recovery.razorpay_payment_id or "").strip()
        capture_key = (
            hashlib.sha256(
                f"razorpay-payment:{payment_id}".encode("utf-8")
            ).hexdigest()
            if payment_id
            else f"legacy-{recovery.pk}"
        )
        Recovery.objects.using(database).filter(pk=recovery.pk).update(
            capture_key=capture_key
        )


class Migration(migrations.Migration):

    dependencies = [
        ("subscription_app", "0021_payment_order_creation_attempt_id_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="subscriptionupgrade",
            name="recovery_lease_token",
            field=models.UUIDField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="subscriptionupgrade",
            name="recovery_lease_expires_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name="subscriptionupgraderecovery",
            name="razorpay_order_id",
            field=models.CharField(blank=True, max_length=100, null=True),
        ),
        migrations.AlterField(
            model_name="subscriptionupgraderecovery",
            name="razorpay_payment_id",
            field=models.CharField(
                blank=True,
                max_length=100,
                null=True,
                unique=True,
            ),
        ),
        migrations.AlterField(
            model_name="subscriptionupgraderecovery",
            name="captured_currency",
            field=models.CharField(blank=True, default="", max_length=3),
        ),
        migrations.AddField(
            model_name="subscriptionupgraderecovery",
            name="capture_key",
            field=models.CharField(
                blank=True,
                max_length=64,
                null=True,
                unique=True,
            ),
        ),
        migrations.AddField(
            model_name="subscriptionupgraderecovery",
            name="resolution_decision",
            field=models.CharField(blank=True, default="", max_length=32),
        ),
        migrations.AddField(
            model_name="subscriptionupgraderecovery",
            name="resolution_reason",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="subscriptionupgraderecovery",
            name="resolved_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="subscriptionupgraderecovery",
            name="resolved_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="resolved_subscription_upgrade_recoveries",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.RunPython(backfill_capture_keys, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="subscriptionupgraderecovery",
            name="capture_key",
            field=models.CharField(max_length=64, unique=True),
        ),
        migrations.CreateModel(
            name="PaymentOrderCreationRecovery",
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
                ("attempt_id", models.UUIDField(blank=True, null=True)),
                (
                    "status",
                    models.CharField(
                        choices=[("OPEN", "Open"), ("RESOLVED", "Resolved")],
                        default="OPEN",
                        max_length=10,
                    ),
                ),
                ("recovery_reason", models.TextField()),
                (
                    "resolution_decision",
                    models.CharField(blank=True, default="", max_length=32),
                ),
                (
                    "resolution_reason",
                    models.TextField(blank=True, default=""),
                ),
                ("resolved_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "company",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="payment_order_creation_recoveries",
                        to="company_app.company",
                    ),
                ),
                (
                    "payment",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="order_creation_recoveries",
                        to="subscription_app.payment",
                    ),
                ),
                (
                    "resolved_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="resolved_payment_order_creation_recoveries",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "indexes": [
                    models.Index(
                        fields=["company", "status"],
                        name="payord_rec_company_status",
                    ),
                ],
            },
        ),
        migrations.AddConstraint(
            model_name="paymentordercreationrecovery",
            constraint=models.UniqueConstraint(
                fields=("payment",),
                condition=models.Q(status="OPEN"),
                name="unique_open_payment_order_recovery",
            ),
        ),
        # Recovery rows may contain nullable provider identifiers. Reverting
        # this schema can fail or discard captured-payment evidence.
        migrations.RunPython(migrations.RunPython.noop),
    ]
