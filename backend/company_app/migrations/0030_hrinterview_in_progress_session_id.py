from datetime import timedelta

from django.db import migrations, models
from django.db.models import F


def mark_attended_interviews_in_progress(apps, schema_editor):
    interview_model = apps.get_model("company_app", "HRInterview")
    database = schema_editor.connection.alias
    deadline = F("scheduled_at") + timedelta(minutes=5)
    (
        interview_model.objects.using(database)
        .filter(
            status="SCHEDULED",
            candidate_joined_at__isnull=False,
            company_joined_at__isnull=False,
            candidate_joined_at__lte=deadline,
            company_joined_at__lte=deadline,
        )
        .update(status="IN_PROGRESS")
    )


def restore_scheduled_status(apps, schema_editor):
    interview_model = apps.get_model("company_app", "HRInterview")
    interview_model.objects.using(schema_editor.connection.alias).filter(
        status="IN_PROGRESS",
    ).update(status="SCHEDULED")


class Migration(migrations.Migration):

    dependencies = [
        ("company_app", "0029_hrinterview_participant_disconnect_state"),
    ]

    operations = [
        migrations.AddField(
            model_name="hrinterview",
            name="session_id",
            field=models.UUIDField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name="hrinterview",
            name="status",
            field=models.CharField(
                choices=[
                    ("SCHEDULED", "Scheduled"),
                    ("IN_PROGRESS", "In Progress"),
                    ("COMPLETED", "Completed"),
                    ("CANCELLED", "Cancelled"),
                    ("MISSED", "Missed"),
                    ("HR_NO_SHOW", "HR No Show"),
                ],
                default="SCHEDULED",
                max_length=20,
            ),
        ),
        migrations.RunPython(
            mark_attended_interviews_in_progress,
            restore_scheduled_status,
        ),
    ]
