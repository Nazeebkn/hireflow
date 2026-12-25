from company_app.models import HRInterview
from company_app.models import JobApplication
from django.db import IntegrityError, transaction
from django.db.models import Q

from core.models import LiveKitWebhookEvent


class HRInterviewRepository:

    @staticmethod
    def get_company_dashboard_interviews(company):
        interviews = (
            HRInterview.objects
            .filter(application__job__company=company)
            .select_related(
                "application__candidate",
                "application__job",
                "application__ai_interview__candidate_report",
            )
        )
        return {
            "scheduled": interviews.filter(
                status__in=[
                    HRInterview.InterviewStatus.SCHEDULED,
                    HRInterview.InterviewStatus.HR_NO_SHOW,
                    HRInterview.InterviewStatus.IN_PROGRESS,
                ]
            ).order_by("scheduled_at"),
            "completed": interviews.filter(
                status=HRInterview.InterviewStatus.COMPLETED
            ).order_by("-updated_at"),
            "cancelled": interviews.filter(
                status=HRInterview.InterviewStatus.CANCELLED
            ).order_by("-updated_at"),
            "missed": interviews.filter(
                status=HRInterview.InterviewStatus.MISSED
            ).order_by("-updated_at"),
        }

    @staticmethod
    def get_company_pending_hr_applications(company):
        return (
            JobApplication.objects
            .filter(
                job__company=company,
                status=JobApplication.ApplicationStatus.FINAL_INTERVIEW,
                hr_interview__isnull=True,
            )
            .select_related(
                "candidate",
                "job",
                "ai_interview__candidate_report",
            )
            .order_by("-updated_at")
        )

    @staticmethod
    def get_interview_for_company_application_for_update(
        application_id,
        company,
        related=False,
    ):
        interviews = HRInterview.objects.select_for_update(of=("self",)).filter(
            application__id=application_id,
            application__job__company=company,
        )
        if related:
            interviews = interviews.select_related(
                "application__candidate__user",
                "application__job",
            )
        return interviews.first()

    @staticmethod
    def save_interview(interview, update_fields=None):
        if update_fields is None:
            return interview.save()
        return interview.save(update_fields=update_fields)

    @staticmethod
    def create_interview(application, scheduled_at, duration, session_id=None):
        return HRInterview.objects.create(
            application=application,
            scheduled_at=scheduled_at,
            duration=duration,
            session_id=session_id,
        )

    @staticmethod
    def get_interview_for_application_for_update(application):
        return (
            HRInterview.objects
            .select_for_update(of=("self",))
            .filter(application=application)
            .first()
        )

    @staticmethod
    def get_interview_for_update(interview_id, statuses=None):
        interviews = HRInterview.objects.select_for_update(of=("self",)).filter(
            id=interview_id
        )
        if statuses is not None:
            interviews = interviews.filter(status__in=statuses)
        return interviews.first()

    @staticmethod
    def get_scheduled_interview_ids_due_before(cutoff):
        return list(
            HRInterview.objects.filter(
                status=HRInterview.InterviewStatus.SCHEDULED,
                scheduled_at__lte=cutoff,
            ).values_list("id", flat=True)
        )

    @staticmethod
    def get_disconnect_interview_ids_due_by(deadline):
        return list(
            HRInterview.objects.filter(
                Q(
                    candidate_disconnect_deadline__lte=deadline,
                    candidate_disconnect_grace_expired_at__isnull=True,
                )
                | Q(
                    company_disconnect_deadline__lte=deadline,
                    company_disconnect_grace_expired_at__isnull=True,
                )
                | Q(
                    disconnect_deadline__lte=deadline,
                    disconnect_grace_expired_at__isnull=True,
                    candidate_disconnect_deadline__isnull=True,
                    company_disconnect_deadline__isnull=True,
                )
            ).values_list("id", flat=True).distinct()
        )

    @staticmethod
    def record_livekit_webhook_event(event_id, event_type, room_name):
        try:
            with transaction.atomic():
                LiveKitWebhookEvent.objects.create(
                    event_id=event_id,
                    event_type=event_type,
                    room_name=room_name,
                )
        except IntegrityError:
            return False
        return True

    @staticmethod
    def get_interview_by_id(interview_id):
        return (
            HRInterview.objects
            .filter(id=interview_id)
            .select_related(
                "application",
                "application__candidate",
                "application__candidate__user",
                "application__job",
                "application__job__company",
                "application__job__company__user",
            )
            .first()
        )

    @staticmethod
    def get_interview_for_candidate(interview_id, candidate):
        return (
            HRInterview.objects
            .filter(
                id=interview_id,
                application__candidate=candidate,
            )
            .select_related(
                "application",
                "application__candidate",
                "application__job",
                "application__job__company",
            )
            .first()
        )

    @staticmethod
    def get_interview_for_company(interview_id, company):
        return (
            HRInterview.objects
            .filter(
                id=interview_id,
                application__job__company=company,
            )
            .select_related(
                "application",
                "application__candidate",
                "application__job",
                "application__job__company",
            )
            .first()
        )