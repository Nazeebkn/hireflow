from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("company_app", "0021_hrinterview_contact_company_email_sent_at"),
    ]

    operations = [
        migrations.AddField(
            model_name="aiinterview",
            name="question_generation_status",
            field=models.CharField(
                choices=[
                    ("PENDING", "Pending"),
                    ("QUEUED", "Queued"),
                    ("RUNNING", "Running"),
                    ("FAILED", "Failed"),
                    ("COMPLETED", "Completed"),
                ],
                default="PENDING",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="aiinterview",
            name="question_generation_updated_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
