from rest_framework import serializers

from company_app.models import HRInterview, JobApplication
from company_app.services.hr_interview.hr_interview_service import (
    HRInterviewService,
)

class CompanyHRInterviewPendingSerializer(serializers.ModelSerializer):
    candidate_name = serializers.SerializerMethodField()
    profile_picture = serializers.CharField(
        source="candidate.profile_picture",
        read_only=True,
    )
    job_title = serializers.CharField(
        source="job.title",
        read_only=True,
    )
    ai_score = serializers.SerializerMethodField()

    class Meta:
        model = JobApplication
        fields = [
            "id",
            "candidate_name",
            "profile_picture",
            "job_title",
            "ai_score",
            "status",
            "applied_at",
        ]

    def get_candidate_name(self, obj):
        return (
            f"{obj.candidate.first_name} "
            f"{obj.candidate.last_name}"
        ).strip()

    def get_ai_score(self, obj):
        report = getattr(
            getattr(obj, "ai_interview", None),
            "candidate_report",
            None,
        )
        return report.overall_score if report else None



class CompanyHRInterviewListSerializer(serializers.ModelSerializer):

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
    can_reschedule = serializers.SerializerMethodField()
    show_disconnect_countdown = serializers.SerializerMethodField()
    disconnect_message = serializers.SerializerMethodField()
    application_id = serializers.IntegerField(
        source="application.id",
        read_only=True,
    )
    candidate_name = serializers.SerializerMethodField()
    profile_picture = serializers.CharField(
        source="application.candidate.profile_picture",
        read_only=True,
    )
    job_title = serializers.CharField(
        source="application.job.title",
        read_only=True,
    )
    job_location = serializers.CharField(
        source="application.job.location",
        read_only=True,
    )
    employment_type = serializers.CharField(
        source="application.job.employment_type",
        read_only=True,
    )
    result = serializers.CharField(
        read_only=True,
        allow_null=True,
    )
    ai_score = serializers.SerializerMethodField()

    class Meta:
        model = HRInterview
        fields = [
            "id",
            "application_id",
            "candidate_name",
            "profile_picture",
            "job_title",
            "job_location",
            "employment_type",
            "result",
            "ai_score",
            "scheduled_at",
            "duration",
            "status",
            "candidate_joined_at",
            "candidate_left_at",
            "company_joined_at",
            "company_left_at",
            "candidate_last_joined_at",
            "company_last_joined_at",
            "candidate_disconnect_started_at",
            "candidate_disconnect_deadline",
            "candidate_disconnect_grace_expired_at",
            "company_disconnect_started_at",
            "company_disconnect_deadline",
            "company_disconnect_grace_expired_at",
            "can_rejoin",
            "can_reschedule",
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

    def get_candidate_name(self, obj):
        candidate = obj.application.candidate
        return (
            f"{candidate.first_name} "
            f"{candidate.last_name}"
        ).strip()

    def get_ai_score(self, obj):
        ai_interview = getattr(
            obj.application,
            "ai_interview",
            None,
        )

        if not ai_interview:
            return None

        report = getattr(
            ai_interview,
            "candidate_report",
            None,
        )

        return report.overall_score if report else None

    def _disconnect_state(self, instance):
        state_cache = getattr(self, "_disconnect_state_cache", None)
        if state_cache is None:
            state_cache = {}
            self._disconnect_state_cache = state_cache
        if instance.pk not in state_cache:
            state_cache[instance.pk] = HRInterviewService.get_disconnect_state(
                instance,
                participant="company",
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

    def get_can_reschedule(self, instance):
        return self._disconnect_state(instance)["can_reschedule"]

    def get_show_disconnect_countdown(self, instance):
        return self._disconnect_state(instance)["show_disconnect_countdown"]

    def get_disconnect_message(self, instance):
        return self._disconnect_state(instance)["disconnect_message"]
