from django.db.models import Count

from company_app.models import Job


class JobRepository:

    @staticmethod
    def create_job(company, validated_data):
        return Job.objects.create(
            company=company,
            **validated_data
        )

    @staticmethod
    def get_job_by_id(job_id):
        return Job.objects.filter(
            id=job_id
        ).first()

    @staticmethod
    def get_job_by_id_for_update(job_id):
        return (
            Job.objects
            .select_for_update()
            .filter(id=job_id)
            .first()
        )

    @staticmethod
    def get_company_jobs(company):
        return (
            Job.objects
            .filter(company=company)
            .annotate(
                application_count=Count("applications")
            )
            .order_by("-created_at")
        )

    @staticmethod
    def count_published_jobs_for_company(company_id):
        return Job.objects.filter(
            company_id=company_id,
            status=Job.JobStatus.PUBLISHED,
        ).count()

    @staticmethod
    def update_job(job, validated_data):
        for field, value in validated_data.items():
            setattr(job, field, value)

        job.save()

        return job

    @staticmethod
    def delete_job(job):
        job.delete()

    @staticmethod
    def close_published_jobs_for_company(company_id, closed_at):
        published_jobs = list(
            Job.objects
            .select_for_update()
            .filter(
                company_id=company_id,
                status=Job.JobStatus.PUBLISHED,
            )
            .order_by("pk")
        )
        if not published_jobs:
            return []

        job_ids = [job.pk for job in published_jobs]
        Job.objects.filter(
            pk__in=job_ids,
            status=Job.JobStatus.PUBLISHED,
        ).update(
            status=Job.JobStatus.CLOSED,
            closed_at=closed_at,
            updated_at=closed_at,
        )
        return [job.title for job in published_jobs]
