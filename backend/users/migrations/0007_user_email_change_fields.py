from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("users", "0006_user_suspension_reason"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="pending_email",
            field=models.EmailField(
                blank=True,
                max_length=255,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="user",
            name="email_change_nonce",
            field=models.CharField(
                blank=True,
                max_length=64,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="user",
            name="google_login_email",
            field=models.EmailField(
                blank=True,
                max_length=255,
                null=True,
            ),
        ),
    ]
