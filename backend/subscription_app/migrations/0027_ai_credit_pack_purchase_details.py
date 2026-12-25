from django.db import migrations, models
import django.db.models.deletion
import django.core.validators


def create_default_credit_packs(apps, schema_editor):
    AICreditPack = apps.get_model("subscription_app", "AICreditPack")
    database = schema_editor.connection.alias
    packs = {
        "Starter": 100,
        "Growth": 500,
        "Pro": 1000,
    }

    for name, credits in packs.items():
        pack, created = AICreditPack.objects.using(database).get_or_create(
            name=name,
            defaults={
                "credits": credits,
                "price": None,
                "currency": "INR",
                "is_active": False,
            },
        )
        if not created and pack.credits != credits:
            pack.credits = credits
            pack.save(using=database, update_fields=["credits"])


class Migration(migrations.Migration):

    dependencies = [
        ("company_app", "0030_hrinterview_in_progress_session_id"),
        ("subscription_app", "0026_add_historical_subscription_payment_snapshots"),
    ]

    operations = [
        migrations.AlterField(
            model_name="aicreditpack",
            name="price",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                max_digits=10,
                null=True,
                validators=[django.core.validators.MinValueValidator(0.01)],
            ),
        ),
        migrations.AddField(
            model_name="payment",
            name="ai_credit_pack",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="payment_records",
                to="subscription_app.aicreditpack",
            ),
        ),
        migrations.AddField(
            model_name="payment",
            name="ai_credit_pack_name_snapshot",
            field=models.CharField(blank=True, max_length=100, null=True),
        ),
        migrations.AddField(
            model_name="payment",
            name="ai_credit_credits_snapshot",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.RunPython(
            create_default_credit_packs,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
