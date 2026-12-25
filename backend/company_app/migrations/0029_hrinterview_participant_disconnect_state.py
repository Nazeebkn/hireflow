from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("company_app", "0028_hrinterview_candidate_leave_granted_at_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="hrinterview",
            name="candidate_disconnect_started_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="hrinterview",
            name="candidate_disconnect_deadline",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="hrinterview",
            name="candidate_disconnect_grace_expired_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="hrinterview",
            name="company_disconnect_started_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="hrinterview",
            name="company_disconnect_deadline",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="hrinterview",
            name="company_disconnect_grace_expired_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
