from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("candidate_app", "0024_alter_notification_notification_type"),
    ]

    operations = [
        migrations.AddField(
            model_name="notification",
            name="action_url",
            field=models.CharField(blank=True, default="", max_length=500),
        ),
    ]
