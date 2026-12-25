import base64
import json
import os
import time
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, call, patch
from uuid import uuid4

from candidate_app.models import CandidateProfile
from candidate_app.services.hr_interview.candidate_hr_interview_service import (
    CandidateHRInterviewService,
)
from company_app.models import Company, HRInterview, Job, JobApplication
from company_app.repositories.hr_interview.hr_interview_repository import (
    HRInterviewRepository,
)
from company_app.services.hr_interview.hr_interview_service import (
    HRInterviewService,
)
from company_app.tasks import (
    enforce_hr_interview_disconnect_access,
    expire_hr_interview_disconnect,
)
from candidate_app.serializers.hr_interview.candidate_hr_interview_serializer import (
    CandidateHRInterviewSerializer,
)
from core.services.livekit_webhook_service import LiveKitWebhookService
from core.services.livekit_service import LiveKitService
from django.test import TestCase
from django.utils import timezone
from livekit import api
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIRequestFactory, force_authenticate
from users.models import User
from core.views import livekit_webhook
from candidate_app.candidate_views.hr_interview.candidate_hr_interview_views import (
    CandidateContactCompanyAPIView,
    CandidateHRInterviewListAPIView,
)
from company_app.views.hr_interview.company_hr_interview_list_views import (
    CompanyHRInterviewListAPIView,
)
# Exercise reschedule eligibility through the authenticated schedule endpoint.
from company_app.views.hr_interview.hr_interview_views import (
    CompanyHRInterviewScheduleAPIView,
)


class HRInterviewDisconnectFlowTests(TestCase):
    def setUp(self):
        self.now = timezone.now().replace(microsecond=0)
        self.scheduled_at = self.now - timedelta(minutes=20)

        self.candidate_user = User.objects.create_user(
            email="disconnect-candidate@example.com",
            role=User.UserRole.CANDIDATE,
        )
        self.candidate = CandidateProfile.objects.create(
            user=self.candidate_user,
            first_name="Casey",
            last_name="Candidate",
            phone_number="1234567890",
            date_of_birth=date(1995, 1, 1),
            gender=CandidateProfile.Gender.OTHER,
            location="Test City",
        )
        self.company_user = User.objects.create_user(
            email="disconnect-company@example.com",
            role=User.UserRole.COMPANY,
        )
        self.company = Company.objects.create(
            user=self.company_user,
            company_name="Test Company",
            industry="Technology",
            company_size="1-10",
            description="Test company",
            contact_person="Hiring Manager",
            contact_phone="1234567890",
            country="Test Country",
            state="Test State",
            city="Test City",
            address="1 Test Street",
            verification_document="company/verification.pdf",
        )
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
            status=JobApplication.ApplicationStatus.FINAL_INTERVIEW,
        )
        self.candidate_joined_at = self.scheduled_at + timedelta(minutes=2)
        self.company_joined_at = self.scheduled_at + timedelta(minutes=3)
        self.interview = HRInterview.objects.create(
            application=self.application,
            scheduled_at=self.scheduled_at,
            duration=60,
            status=HRInterview.InterviewStatus.IN_PROGRESS,
            session_id=uuid4(),
            candidate_joined_at=self.candidate_joined_at,
            candidate_last_joined_at=self.candidate_joined_at,
            company_joined_at=self.company_joined_at,
            company_last_joined_at=self.company_joined_at,
        )

    def send_webhook(
        self,
        participant,
        event_type,
        event_time,
        event_id,
        session_id=None,
    ):
        session_id = session_id or self.interview.session_id
        identity = (
            f"candidate-{self.candidate.id}"
            if participant == "candidate"
            else f"company-{self.company_user.id}"
        )
        LiveKitWebhookService.process_event(
            SimpleNamespace(
                event=event_type,
                id=event_id,
                room=SimpleNamespace(
                    name=LiveKitService.get_hr_interview_room_name(
                        self.interview.id,
                        session_id,
                    ),
                ),
                participant=SimpleNamespace(
                    identity=identity,
                    metadata=str(session_id) if session_id else "",
                ),
                created_at=int(event_time.timestamp()),
            )
        )
        self.interview.refresh_from_db()

    def disconnect(self, participant, event_id="participant-left"):
        disconnected_at = self.now - timedelta(minutes=4)
        self.send_webhook(
            participant,
            "participant_left",
            disconnected_at,
            event_id,
        )
        return disconnected_at

    def issue_interview_token(self, participant):
        identity = (
            f"candidate-{self.candidate.id}"
            if participant == "candidate"
            else f"company-{self.company_user.id}"
        )
        participant_name = (
            "Casey Candidate"
            if participant == "candidate"
            else "Hiring Manager"
        )
        with patch.dict(
            os.environ,
            {
                "LIVEKIT_API_KEY": "test-key",
                "LIVEKIT_API_SECRET": (
                    "test-secret-value-that-is-at-least-32-bytes"
                ),
            },
        ):
            return LiveKitService.generate_token(
                room_name=LiveKitService.get_hr_interview_room_name(
                    self.interview.id,
                    self.interview.session_id,
                ),
                identity=identity,
                participant_name=participant_name,
                ttl=self.interview.scheduled_end_at - timezone.now(),
                session_id=self.interview.session_id,
            )

    def test_livekit_service_removes_participant_with_server_api(self):
        room_service = SimpleNamespace(
            remove_participant=AsyncMock(),
        )
        client = SimpleNamespace(
            room=room_service,
            aclose=AsyncMock(),
        )
        with (
            patch.dict(
                os.environ,
                {
                    "LIVEKIT_URL": "https://livekit.example.test",
                    "LIVEKIT_API_KEY": "test-key",
                    "LIVEKIT_API_SECRET": (
                        "test-secret-value-that-is-at-least-32-bytes"
                    ),
                },
            ),
            patch(
                "core.services.livekit_service.api.LiveKitAPI",
                return_value=client,
            ),
        ):
            timestamp_before_call = int(time.time())
            removed = LiveKitService.remove_participant(
                "test-room",
                "company-123",
            )
            timestamp_after_call = int(time.time())

        self.assertTrue(removed)
        request = room_service.remove_participant.await_args.args[0]
        self.assertEqual(request.room, "test-room")
        self.assertEqual(request.identity, "company-123")
        self.assertGreaterEqual(
            request.revoke_token_ts,
            timestamp_before_call,
        )
        self.assertLessEqual(
            request.revoke_token_ts,
            timestamp_after_call,
        )
        client.aclose.assert_awaited_once()

    def test_livekit_removal_handles_an_absent_participant(self):
        room_service = SimpleNamespace(
            remove_participant=AsyncMock(
                side_effect=api.twirp_client.TwirpError(
                    code="not_found",
                    msg="participant not found",
                    status=404,
                )
            ),
        )
        client = SimpleNamespace(
            room=room_service,
            aclose=AsyncMock(),
        )
        with (
            patch.dict(
                os.environ,
                {
                    "LIVEKIT_URL": "https://livekit.example.test",
                    "LIVEKIT_API_KEY": "test-key",
                    "LIVEKIT_API_SECRET": (
                        "test-secret-value-that-is-at-least-32-bytes"
                    ),
                },
            ),
            patch(
                "core.services.livekit_service.api.LiveKitAPI",
                return_value=client,
            ),
        ):
            timestamp_before_call = int(time.time())
            removed = LiveKitService.remove_participant(
                "test-room",
                "company-123",
            )
            timestamp_after_call = int(time.time())

        self.assertFalse(removed)
        request = room_service.remove_participant.await_args.args[0]
        self.assertGreaterEqual(
            request.revoke_token_ts,
            timestamp_before_call,
        )
        self.assertLessEqual(
            request.revoke_token_ts,
            timestamp_after_call,
        )
        client.aclose.assert_awaited_once()

    def test_disconnect_expiry_queues_room_access_enforcement(self):
        disconnected_at = self.disconnect("company")
        deadline = disconnected_at + timedelta(minutes=5)

        with (
            patch(
                "company_app.tasks."
                "enforce_hr_interview_disconnect_access.apply_async"
            ) as enqueue_enforcement,
            self.captureOnCommitCallbacks(execute=True),
        ):
            expired = HRInterviewService.expire_disconnect_grace(
                self.interview.id,
                participant="company",
                expected_deadline=deadline,
                now=deadline + timedelta(seconds=1),
            )

        self.assertTrue(expired)
        enqueue_enforcement.assert_called_once()
        self.assertEqual(
            enqueue_enforcement.call_args.kwargs["args"],
            (
                self.interview.id,
                "company",
                deadline.isoformat(),
            ),
        )

    def test_company_disconnect_starts_persisted_five_minute_grace(self):
        disconnected_at = self.disconnect("company")

        self.assertEqual(
            self.interview.disconnect_participant,
            HRInterview.DisconnectParticipant.COMPANY,
        )
        self.assertEqual(self.interview.disconnect_started_at, disconnected_at)
        self.assertEqual(
            self.interview.disconnect_deadline,
            disconnected_at + timedelta(minutes=5),
        )
        self.assertEqual(
            self.interview.company_disconnect_started_at,
            disconnected_at,
        )
        self.assertEqual(
            self.interview.company_disconnect_deadline,
            disconnected_at + timedelta(minutes=5),
        )
        self.assertEqual(self.interview.status, HRInterview.InterviewStatus.IN_PROGRESS)

    def test_company_rejoin_within_grace_clears_disconnect_state(self):
        disconnected_at = self.disconnect("company")
        deadline = disconnected_at + timedelta(minutes=5)
        scheduled_end_at = self.interview.scheduled_end_at
        self.assertGreater(
            HRInterviewService.validate_room_join(
                self.interview,
                participant="company",
                now=self.now,
            ),
            timedelta(0),
        )

        self.send_webhook(
            "company",
            "participant_joined",
            disconnected_at + timedelta(minutes=4),
            "company-rejoined",
        )

        self.assertIsNone(self.interview.disconnect_deadline)
        self.assertIsNone(self.interview.disconnect_participant)
        self.assertIsNone(self.interview.company_disconnect_deadline)
        self.assertEqual(self.interview.status, HRInterview.InterviewStatus.IN_PROGRESS)
        self.assertEqual(self.interview.scheduled_end_at, scheduled_end_at)
        # A timely reconnect clears the expiry policy and cannot unlock Reschedule.
        state_after_rejoin = HRInterviewService.get_disconnect_state(
            self.interview,
            participant="company",
            now=deadline + timedelta(seconds=1),
        )
        self.assertFalse(state_after_rejoin["can_reschedule"])
        with patch(
            "company_app.services.hr_interview.hr_interview_service.timezone.now",
            return_value=deadline + timedelta(seconds=1),
        ):
            with self.assertRaises(ValidationError):
                HRInterviewService.schedule_interview(
                    company=self.company,
                    application_id=self.application.id,
                    scheduled_at=deadline + timedelta(days=2),
                    duration=45,
                )

    def test_company_timeout_grants_candidate_leave_without_missed_status(self):
        disconnected_at = self.disconnect("company")
        deadline = disconnected_at + timedelta(minutes=5)

        expired = HRInterviewService.expire_disconnect_grace(
            self.interview.id,
            participant="company",
            expected_deadline=deadline,
            now=deadline + timedelta(seconds=1),
        )

        self.assertTrue(expired)
        # A duplicate Celery delivery must not repeat the expiry transition.
        duplicate_expired = HRInterviewService.expire_disconnect_grace(
            self.interview.id,
            participant="company",
            expected_deadline=deadline,
            now=deadline + timedelta(seconds=2),
        )
        self.assertFalse(duplicate_expired)
        self.interview.refresh_from_db()
        self.assertEqual(self.interview.status, HRInterview.InterviewStatus.IN_PROGRESS)
        self.assertEqual(
            self.interview.candidate_leave_granted_at,
            deadline,
        )
        state = HRInterviewService.get_disconnect_state(
            self.interview,
            participant="candidate",
            now=deadline + timedelta(seconds=1),
        )
        self.assertTrue(state["can_leave"])
        self.assertEqual(
            state["disconnect_message"],
            "The company couldn't rejoin the interview. You can now leave "
            "this room. The company will contact you.",
        )

    # A stale join event cannot undo the persisted timeout.
    def test_delayed_company_rejoin_after_expiry_does_not_restore_policy(self):
        disconnected_at = self.disconnect("company")
        deadline = disconnected_at + timedelta(minutes=5)
        HRInterviewService.expire_disconnect_grace(
            self.interview.id,
            participant="company",
            expected_deadline=deadline,
            now=deadline + timedelta(seconds=1),
        )

        self.send_webhook(
            "company",
            "participant_joined",
            disconnected_at + timedelta(minutes=4),
            "company-rejoin-webhook-delayed",
        )

        self.assertEqual(self.interview.company_disconnect_deadline, deadline)
        self.assertEqual(
            self.interview.company_disconnect_grace_expired_at,
            deadline,
        )
        self.assertEqual(self.interview.candidate_leave_granted_at, deadline)
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.IN_PROGRESS,
        )
        state = HRInterviewService.get_disconnect_state(
            self.interview,
            participant="candidate",
        )
        self.assertTrue(state["can_leave"])
        self.assertFalse(state["can_rejoin"])

    def test_candidate_disconnect_starts_grace_and_rejoin_clears_it(self):
        disconnected_at = self.disconnect("candidate")
        self.assertEqual(
            self.interview.candidate_disconnect_started_at,
            disconnected_at,
        )
        self.assertEqual(
            self.interview.candidate_disconnect_deadline,
            disconnected_at + timedelta(minutes=5),
        )
        scheduled_end_at = self.interview.scheduled_end_at

        self.send_webhook(
            "candidate",
            "participant_joined",
            disconnected_at + timedelta(minutes=4),
            "candidate-rejoined",
        )

        self.assertIsNone(self.interview.disconnect_deadline)
        self.assertIsNone(self.interview.disconnect_participant)
        self.assertIsNone(self.interview.candidate_disconnect_deadline)
        self.assertEqual(self.interview.status, HRInterview.InterviewStatus.IN_PROGRESS)
        self.assertEqual(self.interview.scheduled_end_at, scheduled_end_at)

    # A delayed join cannot restore a Candidate timeout after it is terminal.
    def test_delayed_candidate_rejoin_after_expiry_remains_missed(self):
        disconnected_at = self.disconnect("candidate")
        deadline = disconnected_at + timedelta(minutes=5)
        HRInterviewService.expire_disconnect_grace(
            self.interview.id,
            participant="candidate",
            expected_deadline=deadline,
            now=deadline + timedelta(seconds=1),
        )
        self.interview.refresh_from_db()
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.MISSED,
        )

        self.send_webhook(
            "candidate",
            "participant_joined",
            disconnected_at + timedelta(minutes=4),
            "candidate-rejoin-webhook-delayed",
        )

        self.assertEqual(self.interview.candidate_disconnect_deadline, deadline)
        self.assertEqual(
            self.interview.candidate_disconnect_grace_expired_at,
            deadline,
        )
        self.assertEqual(self.interview.company_leave_granted_at, deadline)
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.MISSED,
        )

    def test_candidate_timeout_sets_missed_and_grants_company_leave(self):
        disconnected_at = self.disconnect("candidate")
        deadline = disconnected_at + timedelta(minutes=5)

        expired = HRInterviewService.expire_disconnect_grace(
            self.interview.id,
            participant="candidate",
            expected_deadline=deadline,
            now=deadline + timedelta(seconds=1),
        )

        self.assertTrue(expired)
        self.interview.refresh_from_db()
        self.assertEqual(self.interview.status, HRInterview.InterviewStatus.MISSED)
        self.assertEqual(self.interview.company_leave_granted_at, deadline)
        state = HRInterviewService.get_disconnect_state(
            self.interview,
            participant="company",
            now=deadline + timedelta(seconds=1),
        )
        self.assertTrue(state["can_leave"])

    def test_interview_report_is_blocked_after_disconnect_timeout(self):
        disconnected_at = self.disconnect("candidate")
        deadline = disconnected_at + timedelta(minutes=5)
        HRInterviewService.expire_disconnect_grace(
            self.interview.id,
            participant="candidate",
            expected_deadline=deadline,
            now=deadline + timedelta(seconds=1),
        )

        with self.assertRaises(ValidationError):
            HRInterviewService.submit_report(
                company=self.company,
                application_id=self.application.id,
                report_data={},
            )

    def test_candidate_cannot_rejoin_after_disconnect_deadline(self):
        disconnected_at = self.disconnect("candidate")
        deadline = disconnected_at + timedelta(minutes=5)

        with self.assertRaises(ValidationError):
            HRInterviewService.validate_room_join(
                self.interview,
                participant="candidate",
                now=deadline,
            )
        with (
            patch(
                "company_app.services.hr_interview.hr_interview_service."
                "timezone.now",
                return_value=deadline,
            ),
            self.assertRaises(ValidationError),
        ):
            CandidateHRInterviewService.generate_candidate_interview_token(
                candidate=self.candidate,
                interview_id=self.interview.id,
            )

    def test_in_progress_rejoin_requires_a_live_participant_cycle(self):
        with self.assertRaises(ValidationError):
            HRInterviewService.validate_room_join(
                self.interview,
                participant="candidate",
                now=self.now,
            )

        self.disconnect("candidate", "candidate-active-recovery")
        self.assertGreater(
            HRInterviewService.validate_room_join(
                self.interview,
                participant="candidate",
                now=self.now,
            ),
            timedelta(0),
        )

    def test_candidate_join_at_disconnect_deadline_is_too_late(self):
        disconnected_at = self.disconnect("candidate")
        deadline = disconnected_at + timedelta(minutes=5)

        self.send_webhook(
            "candidate",
            "participant_joined",
            deadline,
            "candidate-rejoined-at-deadline",
        )

        self.assertEqual(
            self.interview.disconnect_grace_expired_at,
            deadline,
        )
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.MISSED,
        )
        self.assertEqual(self.interview.company_leave_granted_at, deadline)

    def test_company_timeout_candidate_leave_does_not_start_candidate_cycle(self):
        disconnected_at = self.disconnect("company")
        company_deadline = disconnected_at + timedelta(minutes=5)
        HRInterviewService.expire_disconnect_grace(
            self.interview.id,
            participant="company",
            expected_deadline=company_deadline,
            now=company_deadline + timedelta(seconds=1),
        )

        self.send_webhook(
            "candidate",
            "participant_left",
            company_deadline + timedelta(seconds=2),
            "candidate-left-after-company-timeout",
        )

        self.assertIsNone(self.interview.candidate_disconnect_deadline)
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.IN_PROGRESS,
        )
        state = HRInterviewService.get_disconnect_state(
            self.interview,
            participant="candidate",
            now=company_deadline + timedelta(seconds=2),
        )
        self.assertTrue(state["can_contact_company"])

    def test_stale_no_show_selection_cannot_miss_rescheduled_interview(self):
        old_session_id = self.interview.session_id
        old_deadline = self.now - timedelta(minutes=15)
        self.interview.status = HRInterview.InterviewStatus.SCHEDULED
        self.interview.company_disconnect_started_at = old_deadline - timedelta(
            minutes=5
        )
        self.interview.company_disconnect_deadline = old_deadline
        self.interview.company_disconnect_grace_expired_at = old_deadline
        self.interview.candidate_leave_granted_at = old_deadline
        self.interview.save(
            update_fields=[
                "status",
                "company_disconnect_started_at",
                "company_disconnect_deadline",
                "company_disconnect_grace_expired_at",
                "candidate_leave_granted_at",
            ]
        )
        original_selection = (
            HRInterviewRepository.get_scheduled_interview_ids_due_before
        )

        def select_then_reschedule(cutoff):
            selected_ids = original_selection(cutoff)
            self.assertIn(self.interview.id, selected_ids)
            with (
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
            ):
                HRInterviewService.schedule_interview(
                    company=self.company,
                    application_id=self.application.id,
                    scheduled_at=self.now + timedelta(days=2),
                    duration=45,
                )
            return selected_ids

        with patch.object(
            HRInterviewRepository,
            "get_scheduled_interview_ids_due_before",
            side_effect=select_then_reschedule,
        ):
            result = HRInterviewService.process_scheduled_interview_expiries(
                now=self.now,
                processing_buffer_minutes=5,
            )

        self.interview.refresh_from_db()
        self.assertEqual(result["missed"], 0)
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.SCHEDULED,
        )
        self.assertEqual(
            self.interview.scheduled_at,
            self.now + timedelta(days=2),
        )
        self.assertIsNone(self.interview.candidate_joined_at)
        self.assertIsNone(self.interview.company_joined_at)
        self.assertNotEqual(self.interview.session_id, old_session_id)

    def test_old_session_webhook_cannot_change_rescheduled_attendance(self):
        old_session_id = self.interview.session_id
        disconnected_at = self.disconnect("company")
        deadline = disconnected_at + timedelta(minutes=5)
        HRInterviewService.expire_disconnect_grace(
            self.interview.id,
            participant="company",
            expected_deadline=deadline,
            now=deadline + timedelta(seconds=1),
        )

        new_scheduled_at = deadline + timedelta(minutes=5)
        with (
            patch(
                "company_app.services.hr_interview.hr_interview_service."
                "timezone.now",
                return_value=deadline + timedelta(seconds=1),
            ),
            patch(
                "company_app.services.hr_interview.hr_interview_service."
                "NotificationService.create_notification"
            ),
            patch.object(HRInterviewService, "send_hr_interview_email"),
        ):
            HRInterviewService.schedule_interview(
                company=self.company,
                application_id=self.application.id,
                scheduled_at=new_scheduled_at,
                duration=45,
            )
        self.interview.refresh_from_db()

        self.send_webhook(
            "company",
            "participant_joined",
            deadline + timedelta(seconds=2),
            "old-session-company-join",
            session_id=old_session_id,
        )

        self.interview.refresh_from_db()
        self.assertIsNone(self.interview.company_joined_at)
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.SCHEDULED,
        )
        self.assertEqual(self.interview.scheduled_at, new_scheduled_at)

    def test_expiry_task_delegates_parsed_deadline_to_service(self):
        deadline = self.now + timedelta(minutes=5)
        with patch.object(
            HRInterviewService,
            "expire_disconnect_grace",
            return_value=True,
        ) as expire:
            result = expire_hr_interview_disconnect.run(
                self.interview.id,
                "company",
                deadline.isoformat(),
            )

        self.assertTrue(result)
        expire.assert_called_once_with(
            interview_id=self.interview.id,
            participant="company",
            expected_deadline=deadline,
        )

    def test_webhook_rejects_invalid_signature(self):
        request = APIRequestFactory().post(
            "/api/webhooks/livekit/",
            data=b"{}",
            content_type="application/json",
            HTTP_AUTHORIZATION="invalid-token",
        )
        with (
            patch.dict(
                os.environ,
                {
                    "LIVEKIT_API_KEY": "test-key",
                    "LIVEKIT_API_SECRET": (
                        "test-secret-value-that-is-at-least-32-bytes"
                    ),
                },
            ),
            patch("core.views.api.WebhookReceiver") as receiver,
        ):
            receiver.return_value.receive.side_effect = ValueError(
                "invalid signature"
            )
            response = livekit_webhook(request)

        self.assertEqual(response.status_code, 401)
        receiver.return_value.receive.assert_called_once()

    def test_candidate_serializer_returns_timezone_aware_disconnect_state(self):
        deadline = self.now + timedelta(minutes=5)
        self.interview.disconnect_participant = (
            HRInterview.DisconnectParticipant.COMPANY
        )
        self.interview.disconnect_started_at = self.now
        self.interview.disconnect_deadline = deadline
        self.interview.save(
            update_fields=[
                "disconnect_participant",
                "disconnect_started_at",
                "disconnect_deadline",
            ]
        )

        data = CandidateHRInterviewSerializer(self.interview).data

        self.assertEqual(data["disconnected_participant"], "company")
        self.assertTrue(data["show_disconnect_countdown"])
        self.assertFalse(data["can_leave"])
        serialized_deadline = datetime.fromisoformat(
            data["disconnect_deadline"].replace("Z", "+00:00")
        )
        self.assertTrue(timezone.is_aware(serialized_deadline))
        serialized_end = datetime.fromisoformat(
            data["scheduled_end_at"].replace("Z", "+00:00")
        )
        self.assertTrue(timezone.is_aware(serialized_end))
        self.assertEqual(serialized_end, self.interview.scheduled_end_at)

    def test_company_cannot_rejoin_after_candidate_timeout(self):
        disconnected_at = self.disconnect("candidate")
        deadline = disconnected_at + timedelta(minutes=5)
        HRInterviewService.expire_disconnect_grace(
            self.interview.id,
            participant="candidate",
            expected_deadline=deadline,
            now=deadline + timedelta(seconds=1),
        )
        self.interview.refresh_from_db()

        self.assertEqual(self.interview.status, HRInterview.InterviewStatus.MISSED)
        with self.assertRaises(ValidationError):
            HRInterviewService.generate_company_interview_token(
                company=self.company,
                interview_id=self.interview.id,
                participant_identity=f"company-{self.company_user.id}",
                participant_name="Hiring Manager",
            )

    def test_rejoin_after_scheduled_end_is_rejected(self):
        with self.assertRaises(ValidationError):
            HRInterviewService.validate_room_join(
                self.interview,
                participant="candidate",
                now=self.interview.scheduled_end_at,
            )

    def test_rejoin_token_expires_at_recovery_deadline(self):
        disconnected_at = self.disconnect(
            "candidate",
            "candidate-token-disconnect",
        )
        recovery_deadline = disconnected_at + timedelta(minutes=5)
        ttl = HRInterviewService.validate_room_join(
            self.interview,
            participant="candidate",
            now=self.now,
        )
        self.assertEqual(ttl, recovery_deadline - self.now)
        with patch.dict(
            os.environ,
            {
                "LIVEKIT_API_KEY": "test-key",
                "LIVEKIT_API_SECRET": "test-secret-value-that-is-at-least-32-bytes",
            },
        ):
            token_created_before = int(time.time())
            token = LiveKitService.generate_token(
                room_name=LiveKitService.get_hr_interview_room_name(
                    self.interview.id,
                    self.interview.session_id,
                ),
                identity=f"candidate-{self.candidate.id}",
                participant_name="Casey Candidate",
                ttl=ttl,
                session_id=self.interview.session_id,
            )
            token_created_after = int(time.time())

        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
        self.assertEqual(claims["metadata"], str(self.interview.session_id))
        expected_lifetime = int(ttl.total_seconds())
        self.assertGreaterEqual(
            claims["exp"],
            token_created_before + expected_lifetime,
        )
        self.assertLessEqual(
            claims["exp"],
            token_created_after + expected_lifetime + 1,
        )

    def test_candidate_and_company_initial_tokens_are_capped(self):
        self.interview.scheduled_at = timezone.now() + timedelta(minutes=1)
        self.interview.status = HRInterview.InterviewStatus.SCHEDULED
        self.interview.candidate_joined_at = None
        self.interview.company_joined_at = None
        self.interview.candidate_last_joined_at = None
        self.interview.company_last_joined_at = None
        self.interview.save(
            update_fields=[
                "scheduled_at",
                "status",
                "candidate_joined_at",
                "company_joined_at",
                "candidate_last_joined_at",
                "company_last_joined_at",
            ]
        )
        self.assertGreater(
            self.interview.scheduled_end_at - timezone.now(),
            timedelta(minutes=10),
        )

        with patch.dict(
            os.environ,
            {
                "LIVEKIT_URL": "https://livekit.example.test",
                "LIVEKIT_API_KEY": "test-key",
                "LIVEKIT_API_SECRET": (
                    "test-secret-value-that-is-at-least-32-bytes"
                ),
            },
        ):
            candidate_result = (
                CandidateHRInterviewService.generate_candidate_interview_token(
                    candidate=self.candidate,
                    interview_id=self.interview.id,
                )
            )
            company_result = (
                HRInterviewService.generate_company_interview_token(
                    company=self.company,
                    interview_id=self.interview.id,
                    participant_identity=f"company-{self.company_user.id}",
                    participant_name="Hiring Manager",
                )
            )

        for participant, token_result in (
            ("candidate", candidate_result),
            ("company", company_result),
        ):
            payload = token_result["token"].split(".")[1]
            payload += "=" * (-len(payload) % 4)
            claims = json.loads(base64.urlsafe_b64decode(payload))
            self.assertLessEqual(
                claims["exp"] - claims["nbf"],
                10 * 60,
                participant,
            )

    def test_livekit_service_caps_tokens_without_an_explicit_ttl(self):
        with patch.dict(
            os.environ,
            {
                "LIVEKIT_API_KEY": "test-key",
                "LIVEKIT_API_SECRET": (
                    "test-secret-value-that-is-at-least-32-bytes"
                ),
            },
        ):
            token = LiveKitService.generate_token(
                room_name="test-room",
                identity="candidate-123",
                participant_name="Candidate",
            )

        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
        self.assertLessEqual(claims["exp"] - claims["nbf"], 10 * 60)

    def test_previously_issued_company_token_is_ejected_after_timeout(self):
        old_token = self.issue_interview_token("company")
        disconnected_at = self.disconnect("company")
        deadline = disconnected_at + timedelta(minutes=5)

        payload = old_token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
        self.assertGreater(claims["exp"], int(deadline.timestamp()))

        HRInterviewService.expire_disconnect_grace(
            self.interview.id,
            participant="company",
            expected_deadline=deadline,
            now=deadline + timedelta(seconds=1),
        )
        company_last_joined_at = self.interview.company_last_joined_at
        company_identity = f"company-{self.company_user.id}"
        late_join = deadline + timedelta(seconds=1)

        with (
            patch(
                "core.services.livekit_webhook_service."
                "LiveKitService.remove_participant"
            ) as remove_participant,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.send_webhook(
                "company",
                "participant_joined",
                late_join,
                "company-old-token-late-join",
            )
            self.send_webhook(
                "company",
                "participant_joined",
                late_join,
                "company-old-token-late-join",
            )

        self.assertEqual(remove_participant.call_count, 2)
        remove_participant.assert_called_with(
            LiveKitService.get_hr_interview_room_name(
                self.interview.id,
                self.interview.session_id,
            ),
            company_identity,
        )
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.IN_PROGRESS,
        )
        self.assertEqual(self.interview.company_last_joined_at, company_last_joined_at)
        self.assertEqual(
            self.interview.company_disconnect_grace_expired_at,
            deadline,
        )
        self.assertTrue(self.interview.candidate_leave_granted_at)

    def test_candidate_timeout_removes_both_and_ignores_delayed_joins(self):
        candidate_token = self.issue_interview_token("candidate")
        company_token = self.issue_interview_token("company")
        disconnected_at = self.disconnect("candidate")
        deadline = disconnected_at + timedelta(minutes=5)
        for token in (candidate_token, company_token):
            payload = token.split(".")[1]
            payload += "=" * (-len(payload) % 4)
            claims = json.loads(base64.urlsafe_b64decode(payload))
            self.assertGreater(claims["exp"], int(deadline.timestamp()))

        HRInterviewService.expire_disconnect_grace(
            self.interview.id,
            participant="candidate",
            expected_deadline=deadline,
            now=deadline + timedelta(seconds=1),
        )

        with patch.object(
            LiveKitService,
            "remove_participant",
        ) as remove_participant:
            result = enforce_hr_interview_disconnect_access.run(
                self.interview.id,
                "candidate",
                deadline.isoformat(),
            )

        self.assertTrue(result)
        self.assertEqual(
            remove_participant.call_args_list,
            [
                call(
                    LiveKitService.get_hr_interview_room_name(
                        self.interview.id,
                        self.interview.session_id,
                    ),
                    f"candidate-{self.candidate.id}",
                ),
                call(
                    LiveKitService.get_hr_interview_room_name(
                        self.interview.id,
                        self.interview.session_id,
                    ),
                    f"company-{self.company_user.id}",
                ),
            ],
        )

        with (
            patch(
                "core.services.livekit_webhook_service."
                "LiveKitService.remove_participant"
            ) as eject_late_join,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.send_webhook(
                "candidate",
                "participant_joined",
                deadline - timedelta(seconds=1),
                "candidate-delayed-pre-deadline-join",
            )
            self.send_webhook(
                "company",
                "participant_joined",
                deadline - timedelta(seconds=1),
                "company-delayed-pre-deadline-join",
            )

        self.assertEqual(eject_late_join.call_count, 2)
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.MISSED,
        )
        self.assertEqual(
            self.interview.candidate_disconnect_grace_expired_at,
            deadline,
        )
        self.assertEqual(
            self.interview.company_last_joined_at,
            self.company_joined_at,
        )

    def test_reconnect_before_deadline_makes_stale_enforcement_noop(self):
        disconnected_at = self.disconnect("company")
        deadline = disconnected_at + timedelta(minutes=5)
        self.send_webhook(
            "company",
            "participant_joined",
            disconnected_at + timedelta(minutes=2),
            "company-rejoined-before-enforcement",
        )

        with patch.object(
            LiveKitService,
            "remove_participant",
        ) as remove_participant:
            result = enforce_hr_interview_disconnect_access.run(
                self.interview.id,
                "company",
                deadline.isoformat(),
            )

        self.assertFalse(result)
        remove_participant.assert_not_called()
        self.assertIsNone(self.interview.company_disconnect_deadline)
        self.assertIsNone(self.interview.company_disconnect_grace_expired_at)

    def test_candidate_timeout_wins_over_overlapping_company_cycle(self):
        candidate_left_at = self.now - timedelta(minutes=7)
        company_left_at = self.now - timedelta(minutes=6)
        self.send_webhook(
            "candidate",
            "participant_left",
            candidate_left_at,
            "candidate-left-before-overlap",
        )
        self.send_webhook(
            "company",
            "participant_left",
            company_left_at,
            "company-left-before-overlap",
        )

        result = HRInterviewService.process_scheduled_interview_expiries(
            now=self.now,
        )

        self.assertEqual(result["disconnect_expired"], 1)
        self.interview.refresh_from_db()
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.MISSED,
        )
        self.assertIsNotNone(self.interview.candidate_disconnect_grace_expired_at)
        self.assertIsNone(self.interview.company_disconnect_grace_expired_at)
        candidate_state = HRInterviewService.get_disconnect_state(
            self.interview,
            participant="candidate",
            now=self.now,
        )
        company_state = HRInterviewService.get_disconnect_state(
            self.interview,
            participant="company",
            now=self.now,
        )
        self.assertFalse(candidate_state["can_contact_company"])
        self.assertFalse(company_state["can_reschedule"])

    def test_duplicate_webhook_does_not_create_another_disconnect(self):
        disconnected_at = self.now - timedelta(minutes=4)
        self.send_webhook(
            "company",
            "participant_left",
            disconnected_at,
            "duplicate-left-event",
        )
        expected_deadline = self.interview.disconnect_deadline

        self.send_webhook(
            "company",
            "participant_left",
            disconnected_at + timedelta(seconds=1),
            "duplicate-left-event",
        )

        self.assertEqual(self.interview.disconnect_deadline, expected_deadline)

    def test_stale_expiry_does_not_expire_a_new_disconnect_cycle(self):
        first_disconnect = self.disconnect("company", "company-left-first")
        first_deadline = first_disconnect + timedelta(minutes=5)
        self.send_webhook(
            "company",
            "participant_joined",
            first_disconnect + timedelta(minutes=2),
            "company-rejoined-first",
        )
        second_disconnect = first_disconnect + timedelta(minutes=3)
        self.send_webhook(
            "company",
            "participant_left",
            second_disconnect,
            "company-left-second",
        )

        expired = HRInterviewService.expire_disconnect_grace(
            self.interview.id,
            participant="company",
            expected_deadline=first_deadline,
            now=first_deadline + timedelta(seconds=1),
        )

        self.assertFalse(expired)
        self.assertEqual(
            self.interview.disconnect_deadline,
            second_disconnect + timedelta(minutes=5),
        )
        self.assertIsNone(self.interview.disconnect_grace_expired_at)

    def test_expired_disconnect_is_not_restarted_by_later_leave_delivery(self):
        disconnected_at = self.disconnect("company", "company-left")
        deadline = disconnected_at + timedelta(minutes=5)
        HRInterviewService.expire_disconnect_grace(
            self.interview.id,
            participant="company",
            expected_deadline=deadline,
            now=deadline + timedelta(seconds=1),
        )

        self.send_webhook(
            "company",
            "participant_left",
            disconnected_at + timedelta(seconds=1),
            "late-duplicate-company-left",
        )

        self.assertEqual(self.interview.disconnect_deadline, deadline)
        self.assertEqual(self.interview.disconnect_grace_expired_at, deadline)

    def test_other_participant_disconnect_starts_after_current_rejoins(self):
        candidate_left = self.now - timedelta(minutes=4)
        company_left = self.now - timedelta(minutes=3)
        self.send_webhook(
            "candidate",
            "participant_left",
            candidate_left,
            "candidate-left-first",
        )
        self.send_webhook(
            "company",
            "participant_left",
            company_left,
            "company-left-while-candidate-away",
        )

        self.assertEqual(
            self.interview.candidate_disconnect_deadline,
            candidate_left + timedelta(minutes=5),
        )
        self.assertEqual(
            self.interview.company_disconnect_deadline,
            company_left + timedelta(minutes=5),
        )

        self.send_webhook(
            "candidate",
            "participant_joined",
            candidate_left + timedelta(minutes=2),
            "candidate-rejoined-first",
        )

        self.assertEqual(
            self.interview.disconnect_participant,
            HRInterview.DisconnectParticipant.COMPANY,
        )
        self.assertEqual(
            self.interview.disconnect_deadline,
            company_left + timedelta(minutes=5),
        )
        self.assertIsNone(self.interview.candidate_disconnect_deadline)
        self.assertEqual(
            self.interview.company_disconnect_deadline,
            company_left + timedelta(minutes=5),
        )

    def test_left_event_before_join_event_still_starts_disconnect_grace(self):
        self.interview.candidate_joined_at = None
        self.interview.candidate_last_joined_at = None
        self.interview.save(
            update_fields=[
                "candidate_joined_at",
                "candidate_last_joined_at",
            ]
        )
        joined_at = self.scheduled_at + timedelta(minutes=2)
        left_at = self.scheduled_at + timedelta(minutes=3)

        self.send_webhook(
            "candidate",
            "participant_left",
            left_at,
            "candidate-left-before-join",
        )
        self.assertIsNone(self.interview.disconnect_deadline)

        self.send_webhook(
            "candidate",
            "participant_joined",
            joined_at,
            "candidate-join-delivered-late",
        )

        self.assertEqual(
            self.interview.disconnect_participant,
            HRInterview.DisconnectParticipant.CANDIDATE,
        )
        self.assertEqual(self.interview.disconnect_started_at, left_at)

    def test_initial_no_show_and_contact_company_flow_remain_available(self):
        self.interview.company_joined_at = None
        self.interview.company_last_joined_at = None
        self.interview.status = HRInterview.InterviewStatus.SCHEDULED
        self.interview.save(
            update_fields=[
                "company_joined_at",
                "company_last_joined_at",
                "status",
            ]
        )
        self.assertTrue(
            HRInterviewService.get_disconnect_state(
                self.interview,
                participant="candidate",
                now=self.now,
            )["can_contact_company"]
        )
        HRInterviewService.process_scheduled_interview_expiries(
            now=self.now,
            grace_period_minutes=5,
            processing_buffer_minutes=6,
        )
        self.interview.refresh_from_db()
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.HR_NO_SHOW,
        )

        with (
            patch(
                "candidate_app.services.hr_interview."
                "candidate_hr_interview_service."
                "CandidateHRInterviewRepository."
                "claim_contact_company_email",
                return_value=True,
            ),
            patch(
                "candidate_app.services.hr_interview."
                "candidate_hr_interview_service.send_mail",
                return_value=1,
            ) as send_mail,
        ):
            result = CandidateHRInterviewService.contact_company(
                self.candidate,
                self.interview.id,
            )

        self.assertEqual(
            result["message"],
            "Company has been notified successfully.",
        )
        send_mail.assert_called_once()

    def test_initial_candidate_no_show_still_becomes_missed(self):
        self.interview.candidate_joined_at = None
        self.interview.candidate_last_joined_at = None
        self.interview.status = HRInterview.InterviewStatus.SCHEDULED
        self.interview.save(
            update_fields=[
                "candidate_joined_at",
                "candidate_last_joined_at",
                "status",
            ]
        )

        result = HRInterviewService.process_scheduled_interview_expiries(
            now=self.now,
            grace_period_minutes=5,
            processing_buffer_minutes=6,
        )

        self.interview.refresh_from_db()
        self.assertEqual(result["missed"], 1)
        self.assertEqual(self.interview.status, HRInterview.InterviewStatus.MISSED)
        self.assertIsNone(self.interview.candidate_joined_at)
        self.assertIsNotNone(self.interview.company_joined_at)

        candidate_request = APIRequestFactory().get(
            "/api/candidate/hr-interviews/"
        )
        force_authenticate(candidate_request, user=self.candidate_user)
        candidate_response = CandidateHRInterviewListAPIView.as_view()(
            candidate_request
        )
        self.assertEqual(
            candidate_response.data[0]["status"],
            HRInterview.InterviewStatus.MISSED,
        )

        company_request = APIRequestFactory().get(
            "/api/company/hr-interviews/"
        )
        force_authenticate(company_request, user=self.company_user)
        company_response = CompanyHRInterviewListAPIView.as_view()(
            company_request
        )
        self.assertEqual(
            company_response.data["missed"][0]["status"],
            HRInterview.InterviewStatus.MISSED,
        )

    def test_both_on_time_joins_transition_to_in_progress(self):
        self.interview.status = HRInterview.InterviewStatus.SCHEDULED
        self.interview.candidate_joined_at = None
        self.interview.company_joined_at = None
        self.interview.candidate_last_joined_at = None
        self.interview.company_last_joined_at = None
        self.interview.save(
            update_fields=[
                "status",
                "candidate_joined_at",
                "company_joined_at",
                "candidate_last_joined_at",
                "company_last_joined_at",
            ]
        )

        self.send_webhook(
            "candidate",
            "participant_joined",
            self.scheduled_at + timedelta(minutes=2),
            "candidate-on-time-join",
        )
        self.assertNotEqual(
            self.interview.status,
            HRInterview.InterviewStatus.IN_PROGRESS,
        )

        self.send_webhook(
            "company",
            "participant_joined",
            self.scheduled_at + timedelta(minutes=3),
            "company-on-time-join",
        )

        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.IN_PROGRESS,
        )

    def test_initial_expiry_does_not_change_in_progress_status(self):
        result = HRInterviewService.process_scheduled_interview_expiries(
            now=self.now,
            processing_buffer_minutes=5,
        )

        self.interview.refresh_from_db()
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.IN_PROGRESS,
        )
        self.assertEqual(result["missed"], 0)
        self.assertEqual(result["hr_no_show"], 0)

    def test_initial_expiry_waits_until_five_minute_deadline(self):
        self.interview.status = HRInterview.InterviewStatus.SCHEDULED
        self.interview.scheduled_at = self.now - timedelta(minutes=5)
        self.interview.candidate_joined_at = None
        self.interview.company_joined_at = None
        self.interview.save(
            update_fields=[
                "status",
                "scheduled_at",
                "candidate_joined_at",
                "company_joined_at",
            ]
        )
        deadline = self.interview.scheduled_at + timedelta(minutes=5)

        early_result = HRInterviewService.process_scheduled_interview_expiries(
            now=deadline - timedelta(seconds=1),
            processing_buffer_minutes=5,
        )
        self.interview.refresh_from_db()
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.SCHEDULED,
        )
        self.assertEqual(early_result["missed"], 0)

        on_time_result = HRInterviewService.process_scheduled_interview_expiries(
            now=deadline,
            processing_buffer_minutes=5,
        )
        self.interview.refresh_from_db()
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.MISSED,
        )
        self.assertEqual(on_time_result["missed"], 1)

    def test_neither_participant_joining_marks_interview_missed(self):
        self.interview.status = HRInterview.InterviewStatus.SCHEDULED
        self.interview.candidate_joined_at = None
        self.interview.company_joined_at = None
        self.interview.save(
            update_fields=[
                "status",
                "candidate_joined_at",
                "company_joined_at",
            ]
        )

        result = HRInterviewService.process_scheduled_interview_expiries(
            now=self.now,
            processing_buffer_minutes=5,
        )

        self.interview.refresh_from_db()
        self.assertEqual(self.interview.status, HRInterview.InterviewStatus.MISSED)
        self.assertEqual(result["missed"], 1)
        self.assertIsNone(self.interview.candidate_joined_at)
        self.assertIsNone(self.interview.company_joined_at)

    def test_company_disconnect_expiry_enables_contact_reschedule_and_email(self):
        disconnected_at = self.disconnect("company")
        deadline = disconnected_at + timedelta(minutes=5)

        # Reschedule remains unavailable just before the persisted deadline.
        state_before_deadline = HRInterviewService.get_disconnect_state(
            self.interview,
            participant="company",
            now=deadline - timedelta(seconds=1),
        )
        self.assertFalse(state_before_deadline["can_reschedule"])
        company_request_before_deadline = APIRequestFactory().get(
            "/api/company/hr-interviews/"
        )
        force_authenticate(
            company_request_before_deadline,
            user=self.company_user,
        )
        with patch(
            "company_app.services.hr_interview.hr_interview_service.timezone.now",
            return_value=deadline - timedelta(seconds=1),
        ):
            company_response_before_deadline = (
                CompanyHRInterviewListAPIView.as_view()(
                    company_request_before_deadline
                )
            )
        self.assertFalse(
            company_response_before_deadline.data["scheduled"][0][
                "can_reschedule"
            ]
        )

        self.assertTrue(
            HRInterviewService.expire_disconnect_grace(
                self.interview.id,
                participant="company",
                expected_deadline=deadline,
                now=deadline + timedelta(seconds=1),
            )
        )
        self.interview.refresh_from_db()
        self.assertEqual(
            self.interview.company_disconnect_grace_expired_at,
            deadline,
        )
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.IN_PROGRESS,
        )

        candidate_state = HRInterviewService.get_disconnect_state(
            self.interview,
            participant="candidate",
            now=deadline + timedelta(seconds=1),
        )
        company_state = HRInterviewService.get_disconnect_state(
            self.interview,
            participant="company",
            now=deadline + timedelta(seconds=1),
        )
        # Company timeout releases Rejoin and enables Reschedule immediately.
        self.assertTrue(candidate_state["can_leave"])
        self.assertTrue(candidate_state["can_contact_company"])
        self.assertFalse(candidate_state["can_rejoin"])
        self.assertTrue(company_state["can_reschedule"])
        self.assertFalse(company_state["can_rejoin"])
        self.assertGreater(
            self.interview.scheduled_end_at,
            deadline + timedelta(seconds=1),
        )
        with self.assertRaises(ValidationError):
            HRInterviewService.validate_room_join(
                self.interview,
                participant="candidate",
                now=deadline + timedelta(seconds=1),
            )
        company_request_at_expiry = APIRequestFactory().get(
            "/api/company/hr-interviews/"
        )
        force_authenticate(company_request_at_expiry, user=self.company_user)
        with patch(
            "company_app.services.hr_interview.hr_interview_service.timezone.now",
            return_value=deadline + timedelta(seconds=1),
        ):
            company_response_at_expiry = CompanyHRInterviewListAPIView.as_view()(
                company_request_at_expiry
            )
        self.assertTrue(
            company_response_at_expiry.data["scheduled"][0]["can_reschedule"]
        )

        with (
            patch(
                "candidate_app.services.hr_interview."
                "candidate_hr_interview_service."
                "CandidateHRInterviewRepository."
                "claim_contact_company_email",
                return_value=True,
            ),
            patch(
                "candidate_app.services.hr_interview."
                "candidate_hr_interview_service.send_mail",
                return_value=1,
            ) as send_mail,
        ):
            result = CandidateHRInterviewService.contact_company(
                self.candidate,
                self.interview.id,
            )

        self.assertEqual(
            result["message"],
            "Company has been notified successfully.",
        )
        send_mail.assert_called_once()
        self.assertIn("disconnected", send_mail.call_args.kwargs["message"])

    def test_company_cannot_rejoin_after_disconnect_deadline(self):
        disconnected_at = self.disconnect("company")
        deadline = disconnected_at + timedelta(minutes=5)

        with self.assertRaises(ValidationError):
            HRInterviewService.validate_room_join(
                self.interview,
                participant="company",
                now=deadline,
            )

    # The service bypasses the normal cutoff once the five-minute deadline expires.
    def test_company_reschedule_allowed_immediately_after_disconnect_expiry(self):
        disconnected_at = self.disconnect("company")
        deadline = disconnected_at + timedelta(minutes=5)
        HRInterviewService.expire_disconnect_grace(
            self.interview.id,
            participant="company",
            expected_deadline=deadline,
            now=deadline + timedelta(seconds=1),
        )

        with patch(
            "company_app.services.hr_interview.hr_interview_service.timezone.now",
            return_value=deadline + timedelta(seconds=1),
        ):
            rescheduled = HRInterviewService.schedule_interview(
                company=self.company,
                application_id=self.application.id,
                scheduled_at=deadline + timedelta(days=2),
                duration=45,
            )

        self.assertEqual(rescheduled.status, HRInterview.InterviewStatus.SCHEDULED)
        self.assertIsNone(rescheduled.company_disconnect_deadline)

    def test_company_reschedule_api_enforces_disconnect_deadline(self):
        disconnected_at = self.disconnect("company")
        deadline = disconnected_at + timedelta(minutes=5)

        def post_reschedule(now):
            request = APIRequestFactory().post(
                f"/api/company/applications/{self.application.id}/hr-interview/",
                {
                    "scheduled_at": (
                        now + timedelta(days=2)
                    ).isoformat(),
                    "duration": 45,
                },
                format="json",
            )
            force_authenticate(request, user=self.company_user)
            with patch(
                "company_app.services.hr_interview.hr_interview_service.timezone.now",
                return_value=now,
            ):
                return CompanyHRInterviewScheduleAPIView.as_view()(
                    request,
                    application_id=self.application.id,
                )

        early_response = post_reschedule(deadline - timedelta(seconds=1))
        self.assertEqual(early_response.status_code, 400)

        eligible_response = post_reschedule(deadline + timedelta(seconds=1))
        self.assertEqual(eligible_response.status_code, 201)
        self.assertGreater(
            self.interview.scheduled_end_at,
            deadline + timedelta(seconds=1),
        )

    def test_candidate_disconnect_expiry_is_missed_and_has_no_other_policy(self):
        disconnected_at = self.disconnect("candidate")
        deadline = disconnected_at + timedelta(minutes=5)

        result = HRInterviewService.process_scheduled_interview_expiries(
            now=deadline + timedelta(seconds=1),
        )

        self.assertEqual(result["disconnect_expired"], 1)
        self.interview.refresh_from_db()
        self.assertEqual(
            self.interview.status,
            HRInterview.InterviewStatus.MISSED,
        )
        candidate_state = HRInterviewService.get_disconnect_state(
            self.interview,
            participant="candidate",
            now=deadline + timedelta(seconds=1),
        )
        company_state = HRInterviewService.get_disconnect_state(
            self.interview,
            participant="company",
            now=deadline + timedelta(seconds=1),
        )
        self.assertFalse(candidate_state["can_contact_company"])
        self.assertFalse(company_state["can_reschedule"])
        self.assertFalse(company_state["can_rejoin"])

        with self.assertRaises(ValidationError):
            HRInterviewService.schedule_interview(
                company=self.company,
                application_id=self.application.id,
                scheduled_at=timezone.now() + timedelta(days=2),
                duration=45,
            )

    def test_candidate_and_company_dashboard_apis_reflect_terminal_timeout(self):
        disconnected_at = self.disconnect("candidate")
        deadline = disconnected_at + timedelta(minutes=5)
        HRInterviewService.process_scheduled_interview_expiries(
            now=deadline + timedelta(seconds=1),
        )

        candidate_request = APIRequestFactory().get("/api/candidate/hr-interviews/")
        force_authenticate(candidate_request, user=self.candidate_user)
        candidate_response = CandidateHRInterviewListAPIView.as_view()(
            candidate_request
        )
        candidate_row = candidate_response.data[0]
        self.assertEqual(candidate_row["status"], HRInterview.InterviewStatus.MISSED)
        self.assertIn("MISSED", candidate_row["disconnect_message"])
        self.assertFalse(candidate_row["can_contact_company"])
        self.assertFalse(candidate_row["can_rejoin"])

        company_request = APIRequestFactory().get("/api/company/hr-interviews/")
        force_authenticate(company_request, user=self.company_user)
        company_response = CompanyHRInterviewListAPIView.as_view()(
            company_request
        )
        missed_row = company_response.data["missed"][0]
        self.assertEqual(missed_row["status"], HRInterview.InterviewStatus.MISSED)
        self.assertFalse(missed_row["can_reschedule"])
        self.assertFalse(missed_row["can_rejoin"])

    def test_candidate_dashboard_contact_company_survives_leave_and_refresh(self):
        disconnected_at = self.disconnect("company")
        deadline = disconnected_at + timedelta(minutes=5)
        HRInterviewService.expire_disconnect_grace(
            self.interview.id,
            participant="company",
            expected_deadline=deadline,
            now=deadline + timedelta(seconds=1),
        )

        request = APIRequestFactory().get("/api/candidate/hr-interviews/")
        force_authenticate(request, user=self.candidate_user)
        response = CandidateHRInterviewListAPIView.as_view()(request)
        self.assertTrue(response.data[0]["can_contact_company"])

        contact_request = APIRequestFactory().post(
            f"/api/candidate/hr-interviews/{self.interview.id}/contact-company/",
            {},
            format="json",
        )
        force_authenticate(contact_request, user=self.candidate_user)
        with patch(
            "candidate_app.services.hr_interview."
            "candidate_hr_interview_service.send_mail",
            return_value=1,
        ):
            contact_response = CandidateContactCompanyAPIView.as_view()(
                contact_request,
                interview_id=self.interview.id,
            )
        self.assertEqual(contact_response.status_code, 200)

        request = APIRequestFactory().get("/api/candidate/hr-interviews/")
        force_authenticate(request, user=self.candidate_user)
        refreshed_response = CandidateHRInterviewListAPIView.as_view()(request)
        refreshed_row = refreshed_response.data[0]
        self.assertFalse(refreshed_row["can_contact_company"])
        self.assertIsNotNone(refreshed_row["contact_company_email_sent_at"])
