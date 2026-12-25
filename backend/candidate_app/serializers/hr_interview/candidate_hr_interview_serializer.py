
from rest_framework import serializers

from company_app.models import HRInterview
from company_app.services.hr_interview.hr_interview_service import (
    HRInterviewService,
)

class CandidateHRInterviewSerializer(serializers.ModelSerializer):

    scheduled_end_at = serializers.DateTimeField(read_only=True)
    disconnected_participant = serializers.CharField(
        source="disconnect_participant",
        read_only=True,
        allow_null=True,
    )
    disconnect_active = serializers.SerializerMethodField()
    disconnect_grace_expired = serializers.SerializerMethodField()
    can_leave = serializers.SerializerMethodField()
    can_rejoin = serializers.SerializerMethodField()
    can_contact_company = serializers.SerializerMethodField()
    show_disconnect_countdown = serializers.SerializerMethodField()
    disconnect_message = serializers.SerializerMethodField()

    application_id = serializers.IntegerField(
        read_only=True,
    )

    job_title = serializers.CharField(
        source="application.job.title",
        read_only=True,
    )

    company_email = serializers.EmailField(
        source="application.job.company.user.email",
        read_only=True,
    )

    status = serializers.ChoiceField(
        choices=HRInterview.InterviewStatus.choices,
        read_only=True,
    )

    report_status = serializers.ChoiceField(
        choices=HRInterview.ReportStatus.choices,
        read_only=True,
    )

    result = serializers.ChoiceField(
        choices=HRInterview.InterviewResult.choices,
        read_only=True,
        allow_null=True,
    )

    cancellation_reason = serializers.ChoiceField(
        choices=HRInterview.CancellationReason.choices,
        read_only=True,
        allow_null=True,
    )

    class Meta:
        model = HRInterview

        fields = [
            "id",
            "application_id",
            "job_title",
            "company_email",
            "scheduled_at",
            "duration",
            "status",
            "report_status",
            "result",
            "feedback",
            "technical_skills_rating",
            "communication_rating",
            "problem_solving_rating",
            "strengths",
            "areas_for_improvement",
            "cancellation_reason",
            "cancellation_note",
            "cancelled_at",
            "created_at",
            "updated_at",
            "candidate_joined_at",
            "candidate_left_at",
            "company_joined_at",
            "company_left_at",
            "candidate_last_joined_at",
            "company_last_joined_at",
            "contact_company_email_sent_at",
            "candidate_disconnect_started_at",
            "candidate_disconnect_deadline",
            "candidate_disconnect_grace_expired_at",
            "company_disconnect_started_at",
            "company_disconnect_deadline",
            "company_disconnect_grace_expired_at",
            "can_rejoin",
            "can_contact_company",
            "scheduled_end_at",
            "disconnected_participant",
            "disconnect_started_at",
            "disconnect_deadline",
            "disconnect_grace_expired",
            "disconnect_grace_expired_at",
            "disconnect_active",
            "can_leave",
            "show_disconnect_countdown",
            "disconnect_message",
        ]

        read_only_fields = fields

    def to_representation(self, instance):

        data = super().to_representation(instance)

        # Do not expose interview report before submission.
        if instance.report_status != HRInterview.ReportStatus.SUBMITTED:
            data["result"] = None
            data["feedback"] = None
            data["technical_skills_rating"] = None
            data["communication_rating"] = None
            data["problem_solving_rating"] = None
            data["strengths"] = None
            data["areas_for_improvement"] = None

        return data

    def _disconnect_state(self, instance):
        state_cache = getattr(self, "_disconnect_state_cache", None)
        if state_cache is None:
            state_cache = {}
            self._disconnect_state_cache = state_cache
        if instance.pk not in state_cache:
            state_cache[instance.pk] = HRInterviewService.get_disconnect_state(
                instance,
                participant="candidate",
            )
        return state_cache[instance.pk]

    def get_disconnect_active(self, instance):
        return self._disconnect_state(instance)["disconnect_active"]

    def get_disconnect_grace_expired(self, instance):
        return self._disconnect_state(instance)["disconnect_grace_expired"]

    def get_can_leave(self, instance):
        return self._disconnect_state(instance)["can_leave"]

    def get_can_rejoin(self, instance):
        return self._disconnect_state(instance)["can_rejoin"]

    def get_can_contact_company(self, instance):
        return self._disconnect_state(instance)["can_contact_company"]

    def get_show_disconnect_countdown(self, instance):
        return self._disconnect_state(instance)["show_disconnect_countdown"]

    def get_disconnect_message(self, instance):
        return self._disconnect_state(instance)["disconnect_message"]
