from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("subscription_app", "0027_ai_credit_pack_purchase_details"),
    ]

    operations = [
        migrations.AddField(
            model_name="aicreditpack",
            name="description",
            field=models.CharField(blank=True, default="", max_length=500),
        ),
    ]
