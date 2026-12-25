from datetime import datetime, timezone
from types import SimpleNamespace

from django.test import SimpleTestCase

from company_app.serializers.hr_interview.company_hr_interview_list_serializer import (
    CompanyHRInterviewListSerializer,
)


class CompanyHRInterviewListSerializerTests(SimpleTestCase):
    def test_includes_hiring_result_and_offer_defaults(self):
        candidate = SimpleNamespace(
            first_name="Taylor",
            last_name="Candidate",
            profile_picture="",
        )
        job = SimpleNamespace(
            title="Software Engineer",
            location="Remote",
            employment_type="FULL_TIME",
        )
        application = SimpleNamespace(
            id=42,
            candidate=candidate,
            job=job,
        )
        interview = SimpleNamespace(
            id=17,
            pk=17,
            application=application,
            result="HIRED",
            ai_interview=None,
            scheduled_at=datetime(2026, 11, 16, tzinfo=timezone.utc),
            duration=30,
            status="COMPLETED",
            scheduled_end_at=datetime(2026, 11, 16, 0, 30, tzinfo=timezone.utc),
            candidate_joined_at=None,
            candidate_left_at=None,
            company_joined_at=None,
            company_left_at=None,
            candidate_last_joined_at=None,
            company_last_joined_at=None,
            disconnect_participant=None,
            disconnect_started_at=None,
            disconnect_deadline=None,
            disconnect_grace_expired_at=None,
            candidate_leave_granted_at=None,
            company_leave_granted_at=None,
            candidate_disconnect_started_at=None,
            candidate_disconnect_deadline=None,
            candidate_disconnect_grace_expired_at=None,
            company_disconnect_started_at=None,
            company_disconnect_deadline=None,
            company_disconnect_grace_expired_at=None,
        )

        data = CompanyHRInterviewListSerializer(interview).data

        self.assertEqual(data["result"], "HIRED")
        self.assertEqual(data["employment_type"], "FULL_TIME")
        self.assertEqual(data["job_location"], "Remote")
        self.assertIn("scheduled_end_at", data)
        self.assertIsNone(data["disconnected_participant"])
        self.assertFalse(data["disconnect_active"])
        self.assertFalse(data["can_leave"])
        self.assertFalse(data["show_disconnect_countdown"])
