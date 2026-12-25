
# Create your tests here.

from datetime import timedelta
from unittest.mock import Mock, patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from company_app.models import HRInterview, JobApplication
from company_app.services.hr_interview.hr_interview_service import (
    HRInterviewService,
)


class HRInterviewReschedulingTests(TestCase):
    def setUp(self):
        self.now = timezone.now()
        self.application = Mock()
        self.application.status = (
            JobApplication.ApplicationStatus.FINAL_INTERVIEW
        )
        self.application.job.title = "Software Engineer"
        self.application.candidate.first_name = "Candidate"
        self.application.candidate.user.email = "candidate@example.com"

        self.interview = Mock()
        self.interview.status = HRInterview.InterviewStatus.SCHEDULED
        self.interview.scheduled_at = self.now + timedelta(days=2)
        self.interview.duration = 30
        self.interview.report_status = HRInterview.ReportStatus.SUBMITTED
        self.interview.feedback = "Existing feedback"

        for field in (
            "candidate_joined_at",
            "candidate_last_joined_at",
            "candidate_left_at",
            "company_joined_at",
            "company_last_joined_at",
            "company_left_at",
            "contact_company_email_sent_at",
        ):
            setattr(self.interview, field, self.now)
        for field in (
            "candidate_disconnect_started_at",
            "candidate_disconnect_deadline",
            "candidate_disconnect_grace_expired_at",
            "company_disconnect_started_at",
            "company_disconnect_deadline",
            "company_disconnect_grace_expired_at",
        ):
            setattr(self.interview, field, None)

        self.select_for_update_patcher = patch(
            "company_app.services.hr_interview.hr_interview_service."
            "HRInterviewRepository.get_interview_for_application_for_update",
            return_value=self.interview,
        )
        self.select_for_update = self.select_for_update_patcher.start()
        self.addCleanup(self.select_for_update_patcher.stop)

        patchers = (
            patch(
                "company_app.services.hr_interview.hr_interview_service."
                "JobApplicationRepository.get_application_by_id_for_company",
                return_value=self.application,
            ),
            patch(
                "company_app.services.hr_interview.hr_interview_service."
                "timezone.now",
                return_value=self.now,
            ),
            patch(
                "company_app.services.hr_interview.hr_interview_service."
                "NotificationService.create_notification"
            ),
            patch.object(HRInterviewService, "send_hr_interview_email"),
        )
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def reschedule(self, scheduled_at=None):
        return HRInterviewService.schedule_interview(
            company=Mock(),
            application_id=58,
            scheduled_at=scheduled_at or self.now + timedelta(days=3),
            duration=45,
        )

    def test_expired_hr_no_show_can_be_rescheduled_and_attendance_is_reset(self):
        self.interview.status = HRInterview.InterviewStatus.HR_NO_SHOW
        self.interview.scheduled_at = self.now - timedelta(minutes=10)

        result = self.reschedule()

        self.assertIs(result, self.interview)
        self.assertEqual(result.status, HRInterview.InterviewStatus.SCHEDULED)
        self.assertEqual(result.scheduled_at, self.now + timedelta(days=3))
        self.assertEqual(result.duration, 45)
        for field in (
            "candidate_joined_at",
            "candidate_last_joined_at",
            "candidate_left_at",
            "company_joined_at",
            "company_last_joined_at",
            "company_left_at",
            "contact_company_email_sent_at",
            "candidate_disconnect_started_at",
            "candidate_disconnect_deadline",
            "candidate_disconnect_grace_expired_at",
            "company_disconnect_started_at",
            "company_disconnect_deadline",
            "company_disconnect_grace_expired_at",
        ):
            self.assertIsNone(getattr(result, field))
        self.assertEqual(
            result.report_status,
            HRInterview.ReportStatus.SUBMITTED,
        )
        self.assertEqual(result.feedback, "Existing feedback")
        result.save.assert_called_once()

    def test_missed_interview_remains_blocked_by_existing_time_rule(self):
        self.interview.status = HRInterview.InterviewStatus.MISSED
        self.interview.scheduled_at = self.now - timedelta(minutes=10)

        with self.assertRaises(ValidationError):
            self.reschedule()

        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.MISSED,
        )
        self.interview.save.assert_not_called()

    def test_completed_interview_cannot_be_rescheduled(self):
        self.interview.status = HRInterview.InterviewStatus.COMPLETED

        with self.assertRaises(ValidationError) as error:
            self.reschedule()

        self.assertIn(
            "Completed HR interviews cannot be rescheduled",
            str(error.exception.detail),
        )
        self.interview.save.assert_not_called()

    def test_upcoming_scheduled_interview_keeps_one_hour_restriction(self):
        self.interview.status = HRInterview.InterviewStatus.SCHEDULED
        self.interview.scheduled_at = self.now + timedelta(minutes=30)

        with self.assertRaises(ValidationError) as error:
            self.reschedule()

        self.assertIn(
            "within one hour",
            str(error.exception.detail),
        )
        self.interview.save.assert_not_called()

    def test_reschedule_still_requires_a_future_requested_time(self):
        self.interview.status = HRInterview.InterviewStatus.HR_NO_SHOW
        self.interview.scheduled_at = self.now - timedelta(minutes=10)

        with self.assertRaises(ValidationError) as error:
            self.reschedule(scheduled_at=self.now)

        self.assertIn(
            "must be in the future",
            str(error.exception.detail),
        )
        self.interview.save.assert_not_called()


from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from candidate_app.models import CandidateProfile, Notification
from candidate_app.serializers.hr_interview.candidate_hr_interview_serializer import (
    CandidateHRInterviewSerializer,
)
from candidate_app.candidate_views.hr_interview.candidate_hr_interview_views import (
    CandidateHRInterviewListAPIView,
)
from company_app.models import Company, HRInterview, Job
from core.services.livekit_webhook_service import LiveKitWebhookService
from company_app.views.hr_interview.hr_interview_views import (
    CompanyHRInterviewReportAPIView,
)
from rest_framework.test import APIRequestFactory, force_authenticate
from users.models import User


class HRInterviewReportSubmissionTests(TestCase):
    def setUp(self):
        self.candidate_user = User.objects.create_user(
            email="candidate-report@example.com",
            role=User.UserRole.CANDIDATE,
        )
        self.candidate = CandidateProfile.objects.create(
            user=self.candidate_user,
            first_name="Candidate",
            last_name="Example",
            phone_number="1234567890",
            date_of_birth=date(1995, 1, 1),
            gender=CandidateProfile.Gender.OTHER,
            location="Test City",
        )
        self.company_user = User.objects.create_user(
            email="company-report@example.com",
            role=User.UserRole.COMPANY,
        )
        self.company = self.create_company(self.company_user, "Acme")
        self.job = Job.objects.create(
            company=self.company,
            title="Software Engineer",
            description="Software engineering role",
            location="Test City",
            employment_type=Job.EmploymentType.FULL_TIME,
        )
        self.application = JobApplication.objects.create(
            candidate=self.candidate,
            job=self.job,
            submitted_resume="resumes/candidate.pdf",
        )
        self.interview = HRInterview.objects.create(
            application=self.application,
            scheduled_at=timezone.now(),
            duration=30,
            status=HRInterview.InterviewStatus.IN_PROGRESS,
            candidate_joined_at=timezone.now(),
            company_joined_at=timezone.now(),
        )
        self.report_data = {
            "result": HRInterview.InterviewResult.HIRED,
            "technical_skills_rating": 8,
            "communication_rating": 9,
            "problem_solving_rating": 8,
            "feedback": (
                "Candidate demonstrated strong technical and "
                "communication skills."
            ),
            "strengths": (
                "Communicated clearly and demonstrated strong debugging skills."
            ),
            "areas_for_improvement": (
                "Could provide more detail when explaining design tradeoffs."
            ),
            "additional_notes": "Private internal evaluation notes.",
        }

    def test_livekit_join_events_persist_both_attendance_timestamps(self):
        self.interview.candidate_joined_at = None
        self.interview.company_joined_at = None
        self.interview.status = HRInterview.InterviewStatus.SCHEDULED
        self.interview.save(
            update_fields=[
                "candidate_joined_at",
                "company_joined_at",
                "status",
            ]
        )

        joined_at = timezone.now()
        participants = (
            ("candidate", self.candidate.id),
            ("company", self.company_user.id),
        )

        for participant_type, participant_id in participants:
            LiveKitWebhookService.process_event(
                SimpleNamespace(
                    event="participant_joined",
                    id=f"{participant_type}-joined",
                    room=SimpleNamespace(
                        name=f"hr-interview-{self.interview.id}"
                    ),
                    participant=SimpleNamespace(
                        identity=f"{participant_type}-{participant_id}"
                    ),
                    created_at=int(joined_at.timestamp()),
                )
            )

        self.interview.refresh_from_db()
        self.assertIsNotNone(self.interview.candidate_joined_at)
        self.assertIsNotNone(self.interview.company_joined_at)
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.IN_PROGRESS,
        )

    @staticmethod
    def create_company(user, company_name):
        return Company.objects.create(
            user=user,
            company_name=company_name,
            industry="Technology",
            company_size="1-10",
            description="Technology company",
            contact_person="Hiring Manager",
            contact_phone="1234567890",
            country="Test Country",
            state="Test State",
            city="Test City",
            address="1 Test Street",
            verification_document="company/verification.pdf",
        )

    def submit_report(self, user=None, payload=None):
        request = APIRequestFactory().post(
            "/api/company/applications/"
            f"{self.application.pk}/hr-interview/report/",
            data=payload if payload is not None else self.report_data,
            format="json",
        )
        force_authenticate(
            request,
            user=user if user is not None else self.company_user,
        )
        return CompanyHRInterviewReportAPIView.as_view()(
            request,
            application_id=self.application.pk,
        )

    def report_notifications(self):
        return Notification.objects.filter(
            user=self.candidate_user,
            notification_type=(
                Notification.NotificationType.HR_INTERVIEW_REPORT_READY
            ),
        )

    def test_attended_interview_submission_completes_and_notifies_once(self):
        response = self.submit_report()

        self.assertEqual(response.status_code, 200)
        self.interview.refresh_from_db()
        self.assertEqual(
            self.interview.report_status,
            HRInterview.ReportStatus.SUBMITTED,
        )
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.COMPLETED,
        )
        self.assertEqual(self.interview.result, self.report_data["result"])
        self.assertEqual(
            self.interview.strengths,
            self.report_data["strengths"],
        )
        self.assertEqual(
            self.interview.areas_for_improvement,
            self.report_data["areas_for_improvement"],
        )
        self.assertEqual(
            self.interview.additional_notes,
            self.report_data["additional_notes"],
        )

        notification = self.report_notifications().get()
        self.assertEqual(notification.title, "HR Interview Report Ready")
        self.assertEqual(
            notification.message,
            "Your HR Interview report is ready. You can now view it "
            "in your application.",
        )

        duplicate_response = self.submit_report()
        self.assertEqual(duplicate_response.status_code, 400)
        self.assertEqual(self.report_notifications().count(), 1)

    def test_attended_hr_no_show_interview_can_be_completed(self):
        self.interview.status = HRInterview.InterviewStatus.HR_NO_SHOW
        self.interview.save(update_fields=["status"])

        response = self.submit_report()

        self.assertEqual(response.status_code, 200)
        self.interview.refresh_from_db()
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.COMPLETED,
        )

    def test_attended_missed_interview_can_be_completed(self):
        self.interview.status = HRInterview.InterviewStatus.MISSED
        self.interview.save(update_fields=["status"])

        response = self.submit_report()

        self.assertEqual(response.status_code, 200)
        self.interview.refresh_from_db()
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.COMPLETED,
        )

    def test_missing_candidate_attendance_rejects_submission(self):
        self.interview.candidate_joined_at = None
        self.interview.save(update_fields=["candidate_joined_at"])

        response = self.submit_report()

        self.assertEqual(response.status_code, 400)
        self.interview.refresh_from_db()
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.IN_PROGRESS,
        )
        self.assertEqual(
            self.interview.report_status,
            HRInterview.ReportStatus.PENDING,
        )
        self.assertEqual(self.report_notifications().count(), 0)

    def test_missing_company_attendance_rejects_submission(self):
        self.interview.company_joined_at = None
        self.interview.save(update_fields=["company_joined_at"])

        response = self.submit_report()

        self.assertEqual(response.status_code, 400)
        self.interview.refresh_from_db()
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.IN_PROGRESS,
        )
        self.assertEqual(
            self.interview.report_status,
            HRInterview.ReportStatus.PENDING,
        )
        self.assertEqual(self.report_notifications().count(), 0)

    def test_another_company_cannot_submit_the_report(self):
        other_company_user = User.objects.create_user(
            email="other-company@example.com",
            role=User.UserRole.COMPANY,
        )
        self.create_company(other_company_user, "Other Company")

        response = self.submit_report(user=other_company_user)

        self.assertEqual(response.status_code, 404)
        self.interview.refresh_from_db()
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.IN_PROGRESS,
        )
        self.assertEqual(self.report_notifications().count(), 0)

    def test_failed_notification_rolls_back_report_submission(self):
        with patch(
            "company_app.services.hr_interview.hr_interview_service."
            "NotificationService.create_notification",
            side_effect=RuntimeError("notification failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.submit_report()

        self.interview.refresh_from_db()
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.IN_PROGRESS,
        )
        self.assertEqual(
            self.interview.report_status,
            HRInterview.ReportStatus.PENDING,
        )
        self.assertIsNone(self.interview.result)
        self.assertEqual(self.report_notifications().count(), 0)

    def test_candidate_serializer_does_not_expose_private_notes(self):
        self.submit_report()
        self.interview.refresh_from_db()

        candidate_data = CandidateHRInterviewSerializer(
            self.interview
        ).data

        self.assertNotIn("additional_notes", candidate_data)
        self.assertEqual(candidate_data["feedback"], self.report_data["feedback"])
        self.assertEqual(candidate_data["result"], self.report_data["result"])
        self.assertEqual(
            candidate_data["technical_skills_rating"],
            self.report_data["technical_skills_rating"],
        )
        self.assertEqual(
            candidate_data["strengths"],
            self.report_data["strengths"],
        )
        self.assertEqual(
            candidate_data["areas_for_improvement"],
            self.report_data["areas_for_improvement"],
        )

    def test_candidate_serializer_hides_unsubmitted_report_fields(self):
        candidate_data = CandidateHRInterviewSerializer(
            self.interview
        ).data

        self.assertIsNone(candidate_data["strengths"])
        self.assertIsNone(candidate_data["areas_for_improvement"])
        self.assertIsNone(candidate_data["feedback"])
        self.assertNotIn("additional_notes", candidate_data)

    def test_candidate_interview_api_only_returns_owned_application_reports(self):
        other_candidate_user = User.objects.create_user(
            email="another-candidate@example.com",
            role=User.UserRole.CANDIDATE,
        )
        other_candidate = CandidateProfile.objects.create(
            user=other_candidate_user,
            first_name="Another",
            last_name="Candidate",
            phone_number="1234567891",
            date_of_birth=date(1996, 2, 2),
            gender=CandidateProfile.Gender.OTHER,
            location="Other City",
        )
        other_application = JobApplication.objects.create(
            candidate=other_candidate,
            job=self.job,
            submitted_resume="resumes/another-candidate.pdf",
        )
        HRInterview.objects.create(
            application=other_application,
            scheduled_at=timezone.now(),
            duration=30,
        )

        request = APIRequestFactory().get("/api/candidate/hr-interviews/")
        force_authenticate(request, user=self.candidate_user)
        response = CandidateHRInterviewListAPIView.as_view()(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["application_id"] for item in response.data],
            [self.application.pk],
        )

    def test_missing_strengths_rejects_submission_without_completion(self):
        payload = {**self.report_data, "strengths": ""}

        response = self.submit_report(payload=payload)

        self.assertEqual(response.status_code, 400)
        self.interview.refresh_from_db()
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.IN_PROGRESS,
        )
        self.assertEqual(
            self.interview.report_status,
            HRInterview.ReportStatus.PENDING,
        )
        self.assertEqual(self.report_notifications().count(), 0)

    def test_missing_areas_for_improvement_rejects_submission(self):
        payload = {
            **self.report_data,
            "areas_for_improvement": "",
        }

        response = self.submit_report(payload=payload)

        self.assertEqual(response.status_code, 400)
        self.interview.refresh_from_db()
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.IN_PROGRESS,
        )
        self.assertEqual(self.report_notifications().count(), 0)
