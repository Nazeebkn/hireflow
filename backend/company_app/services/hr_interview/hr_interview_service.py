
from django.db import transaction
from django.utils import timezone

from rest_framework.exceptions import NotFound, ValidationError

from company_app.models import (
    HRInterview,
    JobApplication,
)

from company_app.repositories.job_application.job_application_repository import (
    JobApplicationRepository,
)

from candidate_app.models import Notification
from candidate_app.services.notification.notification_service import (
    NotificationService,
)

from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
import logging

import os
import uuid

from core.services.livekit_service import LiveKitService

from company_app.repositories.hr_interview.hr_interview_repository import (
    HRInterviewRepository,
)

logger = logging.getLogger(__name__)

class HRInterviewService:
    
    @staticmethod
    def get_company_hr_interviews(company):

        if not company:
            raise NotFound("Company profile not found.")

        data = HRInterviewRepository.get_company_dashboard_interviews(company)
        data["pending_schedule"] = (
            HRInterviewRepository.get_company_pending_hr_applications(company)
        )
        return data
        
        


    @staticmethod
    @transaction.atomic
    def schedule_interview(
        company,
        application_id,
        scheduled_at,
        duration,
        reschedule_reason="",
        reschedule_note="",
    ):
        if not company:
            raise NotFound("Company profile not found.")

        application = (
            JobApplicationRepository
            .get_application_by_id_for_company(
                company=company,
                application_id=application_id,
            )
        )

        if not application:
            raise NotFound("Application not found.")

        if (
            application.status
            != JobApplication.ApplicationStatus.FINAL_INTERVIEW
        ):
            raise ValidationError(
                "HR interview can only be scheduled "
                "for candidates who passed the AI interview."
            )

        now = timezone.now()

        if scheduled_at <= now:
            raise ValidationError(
                "Interview date and time must be in the future."
            )

        if duration <= 0:
            raise ValidationError(
                "Interview duration must be greater than zero."
            )

        interview = (
            HRInterviewRepository
            .get_interview_for_application_for_update(application)
        )

        is_reschedule = interview is not None

        if interview:
            if interview.status == HRInterview.InterviewStatus.COMPLETED:
                raise ValidationError(
                    "Completed HR interviews cannot be rescheduled."
                )

            time_until_interview = interview.scheduled_at - now
            candidate_disconnect_expired = (
                HRInterviewService._disconnect_cycle_expired(
                    HRInterviewService._get_disconnect_cycle(
                        interview,
                        "candidate",
                    ),
                    now,
                )
            )
            company_disconnect_expired = (
                HRInterviewService._disconnect_cycle_expired(
                    HRInterviewService._get_disconnect_cycle(
                        interview,
                        "company",
                    ),
                    now,
                )
            )
            # Company disconnect expiry releases the reschedule cutoff immediately.
            company_disconnect_reschedule_eligible = (
                interview.status
                in (
                    HRInterview.InterviewStatus.SCHEDULED,
                    HRInterview.InterviewStatus.IN_PROGRESS,
                )
                and company_disconnect_expired
            )
            if (
                interview.status == HRInterview.InterviewStatus.MISSED
                and candidate_disconnect_expired
            ):
                raise ValidationError(
                    "Candidate disconnect timeouts cannot be rescheduled."
                )
            expired_hr_no_show = (
                interview.status == HRInterview.InterviewStatus.HR_NO_SHOW
                and time_until_interview <= timedelta(0)
            )

            if (
                time_until_interview <= timedelta(hours=1)
                and not expired_hr_no_show
                # Apply the disconnect-expiry eligibility to the reschedule endpoint.
                and not company_disconnect_reschedule_eligible
            ):
                raise ValidationError(
                    "HR interviews cannot be rescheduled "
                    "within one hour of their scheduled start time."
                )

            interview.scheduled_at = scheduled_at
            interview.duration = duration
            interview.status = HRInterview.InterviewStatus.SCHEDULED
            # A reschedule starts a new LiveKit session while retaining the room name.
            interview.session_id = uuid.uuid4()
            for field in (
                "candidate_joined_at",
                "candidate_last_joined_at",
                "candidate_left_at",
                "company_joined_at",
                "company_last_joined_at",
                "company_left_at",
                "contact_company_email_sent_at",
            ):
                setattr(interview, field, None)
            for field in (
                "disconnect_participant",
                "disconnect_started_at",
                "disconnect_deadline",
                "disconnect_grace_expired_at",
                "candidate_disconnect_started_at",
                "candidate_disconnect_deadline",
                "candidate_disconnect_grace_expired_at",
                "company_disconnect_started_at",
                "company_disconnect_deadline",
                "company_disconnect_grace_expired_at",
                "candidate_leave_granted_at",
                "company_leave_granted_at",
            ):
                setattr(interview, field, None)
            HRInterviewRepository.save_interview(interview)

        else:
            interview = HRInterviewRepository.create_interview(
                application=application,
                scheduled_at=scheduled_at,
                duration=duration,
                session_id=uuid.uuid4(),
            )

        notification_title = (
            "HR Interview Rescheduled"
            if is_reschedule
            else "HR Interview Scheduled"
        )

        notification_message = (
            f"Your HR interview for {application.job.title} "
            f"has been {'rescheduled' if is_reschedule else 'scheduled'} "
            f"for "
            f"{timezone.localtime(interview.scheduled_at).strftime('%d %b %Y, %I:%M %p')}."
        )

        if is_reschedule:
            reason_label = dict(
                HRInterview.RescheduleReason.choices
            ).get(reschedule_reason, reschedule_reason)

            if reason_label:
                notification_message += f"\nReason: {reason_label}"

            if reschedule_note.strip():
                notification_message += (
                    f"\nAdditional Details: {reschedule_note.strip()}"
                )

        
        NotificationService.create_notification(
            user=application.candidate.user,
            notification_type=(
                Notification.NotificationType.HR_INTERVIEW_RESCHEDULED
                if is_reschedule
                else Notification.NotificationType.HR_INTERVIEW_SCHEDULED
            ),
            title=notification_title,
            message=notification_message,
        )

        candidate_name = application.candidate.first_name
        interview_datetime = timezone.localtime(
            interview.scheduled_at
        ).strftime("%d %B %Y, %I:%M %p")

        email_subject = (
            "HireFlow - HR Interview Rescheduled"
            if is_reschedule
            else "HireFlow - HR Interview Scheduled"
        )

        email_message = (
            f"Hello {candidate_name},\n\n"
            f"Your HR interview for {application.job.title} "
            f"has been "
            f"{'rescheduled' if is_reschedule else 'scheduled'}.\n\n"
            f"Date & Time: {interview_datetime}\n"
            f"Duration: {interview.duration} minutes\n\n"
            "Please be available at the scheduled time.\n\n"
            "Regards,\n"
            "HireFlow Team"
        )
        
        if is_reschedule:
            reason_label = dict(
                HRInterview.RescheduleReason.choices
            ).get(reschedule_reason, reschedule_reason)

            if reason_label:
                email_message += (
                    f"\nReschedule Reason: {reason_label}\n"
                )

            if reschedule_note.strip():
                email_message += (
                    f"Additional Details: {reschedule_note.strip()}\n"
                )

        HRInterviewService.send_hr_interview_email(
            recipient_email=application.candidate.user.email,
            subject=email_subject,
            message=email_message,
        )

        return interview


    
    
    
    INITIAL_GRACE_PERIOD = timedelta(minutes=5)
    DISCONNECT_GRACE_PERIOD = timedelta(minutes=5)

    @staticmethod
    def _disconnect_field_names(participant):
        return (
            f"{participant}_disconnect_started_at",
            f"{participant}_disconnect_deadline",
            f"{participant}_disconnect_grace_expired_at",
        )

    @staticmethod
    def _get_disconnect_cycle(interview, participant):
        started_field, deadline_field, expired_field = (
            HRInterviewService._disconnect_field_names(participant)
        )
        started_at = getattr(interview, started_field)
        deadline = getattr(interview, deadline_field)
        expired_at = getattr(interview, expired_field)
        if (
            deadline is None
            and interview.disconnect_participant == participant
        ):
            started_at = interview.disconnect_started_at
            deadline = interview.disconnect_deadline
            expired_at = interview.disconnect_grace_expired_at
        return {
            "started_at": started_at,
            "deadline": deadline,
            "expired_at": expired_at,
        }

    @staticmethod
    def _migrate_legacy_disconnect_cycle(interview):
        participant = interview.disconnect_participant
        if participant not in ("candidate", "company"):
            return []
        started_field, deadline_field, expired_field = (
            HRInterviewService._disconnect_field_names(participant)
        )
        if getattr(interview, deadline_field) is not None:
            return []
        setattr(interview, started_field, interview.disconnect_started_at)
        setattr(interview, deadline_field, interview.disconnect_deadline)
        setattr(
            interview,
            expired_field,
            interview.disconnect_grace_expired_at,
        )
        return [started_field, deadline_field, expired_field]

    @staticmethod
    def _sync_legacy_disconnect_projection(interview, preferred=None):
        participants = (
            (preferred, "candidate", "company")
            if preferred
            else ("candidate", "company")
        )
        selected = None
        for participant in dict.fromkeys(participants):
            cycle = HRInterviewService._get_disconnect_cycle(
                interview,
                participant,
            )
            if cycle["deadline"] is not None:
                selected = (participant, cycle)
                break

        if selected is None:
            values = (None, None, None, None)
        else:
            participant, cycle = selected
            values = (
                participant,
                cycle["started_at"],
                cycle["deadline"],
                cycle["expired_at"],
            )
        (
            interview.disconnect_participant,
            interview.disconnect_started_at,
            interview.disconnect_deadline,
            interview.disconnect_grace_expired_at,
        ) = values
        return [
            "disconnect_participant",
            "disconnect_started_at",
            "disconnect_deadline",
            "disconnect_grace_expired_at",
        ]

    @staticmethod
    def _disconnect_cycle_expired(cycle, now):
        return cycle["expired_at"] is not None or (
            cycle["deadline"] is not None and now >= cycle["deadline"]
        )

    @staticmethod
    def should_reject_livekit_join(interview, joined_at):
        if interview.status in (
            HRInterview.InterviewStatus.MISSED,
            HRInterview.InterviewStatus.COMPLETED,
            HRInterview.InterviewStatus.CANCELLED,
        ):
            return True

        for current_participant in ("candidate", "company"):
            cycle = HRInterviewService._get_disconnect_cycle(
                interview,
                current_participant,
            )
            if cycle["expired_at"] is not None or (
                cycle["deadline"] is not None
                and joined_at >= cycle["deadline"]
            ):
                return True
        return False

    @staticmethod
    def persist_disconnect_timeouts_before_join(interview, joined_at):
        for participant in ("candidate", "company"):
            if interview.status == HRInterview.InterviewStatus.MISSED:
                break
            cycle = HRInterviewService._get_disconnect_cycle(
                interview,
                participant,
            )
            if (
                cycle["deadline"] is not None
                and cycle["expired_at"] is None
                and joined_at >= cycle["deadline"]
            ):
                expired = HRInterviewService.expire_disconnect_grace(
                    interview_id=interview.id,
                    participant=participant,
                    expected_deadline=cycle["deadline"],
                    now=joined_at,
                )
                if expired:
                    break

    @staticmethod
    def _attended_within_initial_grace(interview, participant):
        joined_at = getattr(interview, f"{participant}_joined_at")
        return (
            joined_at is not None
            and joined_at
            <= interview.scheduled_at
            + HRInterviewService.INITIAL_GRACE_PERIOD
        )

    @staticmethod
    def both_attended_within_initial_grace(interview):
        return (
            HRInterviewService._attended_within_initial_grace(
                interview, "candidate"
            )
            and HRInterviewService._attended_within_initial_grace(
                interview, "company"
            )
        )

    @staticmethod
    def update_initial_attendance_status(
        interview,
        now=None,
        grace_period_minutes=None,
    ):
        now = now or timezone.now()
        grace_period = (
            HRInterviewService.INITIAL_GRACE_PERIOD
            if grace_period_minutes is None
            else timedelta(minutes=grace_period_minutes)
        )
        if interview.status not in (
            HRInterview.InterviewStatus.SCHEDULED,
            HRInterview.InterviewStatus.HR_NO_SHOW,
            HRInterview.InterviewStatus.MISSED,
        ):
            return False

        candidate_cycle = HRInterviewService._get_disconnect_cycle(
            interview,
            "candidate",
        )
        if HRInterviewService._disconnect_cycle_expired(
            candidate_cycle,
            now,
        ):
            return False

        deadline = interview.scheduled_at + grace_period
        candidate_attended = (
            interview.candidate_joined_at is not None
            and interview.candidate_joined_at <= deadline
        )
        company_attended = (
            interview.company_joined_at is not None
            and interview.company_joined_at <= deadline
        )

        if candidate_attended and company_attended:
            next_status = HRInterview.InterviewStatus.IN_PROGRESS
        elif now < deadline:
            return False
        elif not candidate_attended:
            next_status = HRInterview.InterviewStatus.MISSED
        else:
            next_status = HRInterview.InterviewStatus.HR_NO_SHOW

        if interview.status == next_status:
            return False
        interview.status = next_status
        return True

    @staticmethod
    def validate_room_join(interview, participant, now=None):
        now = now or timezone.now()
        grace_deadline = interview.scheduled_at + HRInterviewService.INITIAL_GRACE_PERIOD

        if now >= interview.scheduled_end_at:
            raise ValidationError("The scheduled interview has ended.")
        if now < interview.scheduled_at - timedelta(minutes=10):
            raise ValidationError("Interview joining is not available yet.")
        if interview.status in (
            HRInterview.InterviewStatus.MISSED,
            HRInterview.InterviewStatus.COMPLETED,
            HRInterview.InterviewStatus.CANCELLED,
        ):
            raise ValidationError(
                "This interview is no longer available to join."
            )

        candidate_cycle = HRInterviewService._get_disconnect_cycle(
            interview,
            "candidate",
        )
        company_cycle = HRInterviewService._get_disconnect_cycle(
            interview,
            "company",
        )
        candidate_disconnect_expired = (
            HRInterviewService._disconnect_cycle_expired(
                candidate_cycle,
                now,
            )
        )
        company_disconnect_expired = (
            HRInterviewService._disconnect_cycle_expired(
                company_cycle,
                now,
            )
        )
        own_cycle = (
            candidate_cycle if participant == "candidate" else company_cycle
        )
        if (
            HRInterviewService._disconnect_cycle_expired(own_cycle, now)
            or (
                participant == "candidate"
                and company_disconnect_expired
            )
        ):
            raise ValidationError(
                "Rejoining is no longer available for this interview."
            )

        both_attended_on_time = HRInterviewService.both_attended_within_initial_grace(
            interview
        )
        if interview.status == HRInterview.InterviewStatus.IN_PROGRESS:
            if (
                not both_attended_on_time
                or own_cycle["deadline"] is None
                or HRInterviewService._disconnect_cycle_expired(
                    own_cycle,
                    now,
                )
            ):
                raise ValidationError(
                    "Rejoining is only available during an active recovery period."
                )
            return min(
                interview.scheduled_end_at - now,
                own_cycle["deadline"] - now,
            )
        if interview.status != HRInterview.InterviewStatus.SCHEDULED:
            raise ValidationError("This interview is not available to join.")
        if both_attended_on_time:
            raise ValidationError(
                "The interview is already in progress; an active recovery "
                "period is required to rejoin."
            )
        if now > grace_deadline:
            raise ValidationError(
                "Both participants must join within the initial grace period."
            )

        participant_joined_at = getattr(
            interview,
            f"{participant}_joined_at",
        )
        if (
            participant_joined_at is not None
            and participant_joined_at > grace_deadline
        ):
            raise ValidationError(
                "The initial interview join period has ended."
            )
        return interview.scheduled_end_at - now

    @staticmethod
    def get_disconnect_state(interview, participant, now=None):
        now = now or timezone.now()
        candidate_cycle = HRInterviewService._get_disconnect_cycle(
            interview,
            "candidate",
        )
        company_cycle = HRInterviewService._get_disconnect_cycle(
            interview,
            "company",
        )
        candidate_expired = HRInterviewService._disconnect_cycle_expired(
            candidate_cycle,
            now,
        )
        company_expired = HRInterviewService._disconnect_cycle_expired(
            company_cycle,
            now,
        )

        selected_participant = None
        selected_cycle = None
        if candidate_expired:
            selected_participant, selected_cycle = "candidate", candidate_cycle
        elif participant == "candidate" and company_cycle["deadline"] is not None:
            selected_participant, selected_cycle = "company", company_cycle
        elif participant == "company" and candidate_cycle["deadline"] is not None:
            selected_participant, selected_cycle = "candidate", candidate_cycle
        elif company_cycle["deadline"] is not None:
            selected_participant, selected_cycle = "company", company_cycle
        elif candidate_cycle["deadline"] is not None:
            selected_participant, selected_cycle = "candidate", candidate_cycle

        deadline = selected_cycle["deadline"] if selected_cycle else None
        deadline_expired = (
            HRInterviewService._disconnect_cycle_expired(
                selected_cycle,
                now,
            )
            if selected_cycle
            else False
        )
        disconnect_active = deadline is not None and not deadline_expired
        can_leave = (
            participant == "candidate"
            and company_expired
            and not candidate_expired
        ) or (
            participant == "company"
            and candidate_expired
        )
        show_countdown = (
            disconnect_active
            and selected_participant != participant
            and not can_leave
        )
        candidate_contact_eligible = (
            company_expired
            and interview.contact_company_email_sent_at is None
            and interview.candidate_joined_at is not None
            and interview.company_joined_at is not None
            and interview.status
            not in (
                HRInterview.InterviewStatus.MISSED,
                HRInterview.InterviewStatus.CANCELLED,
                HRInterview.InterviewStatus.COMPLETED,
            )
        )
        initial_no_show_contact_eligible = (
            interview.status
            in (
                HRInterview.InterviewStatus.SCHEDULED,
                HRInterview.InterviewStatus.HR_NO_SHOW,
            )
            and interview.candidate_joined_at is not None
            and interview.candidate_joined_at
            <= interview.scheduled_at
            + HRInterviewService.INITIAL_GRACE_PERIOD
            and interview.company_joined_at is None
            and now >= interview.scheduled_at
            + HRInterviewService.INITIAL_GRACE_PERIOD
        )
        # Company timeout makes Reschedule eligible as soon as its deadline expires.
        company_reschedule_eligible = (
            interview.status
            in (
                HRInterview.InterviewStatus.SCHEDULED,
                HRInterview.InterviewStatus.IN_PROGRESS,
            )
            and company_expired
        ) or (
            interview.status == HRInterview.InterviewStatus.HR_NO_SHOW
            and now >= interview.scheduled_at
        )

        message = ""
        if candidate_expired:
            message = (
                "You did not rejoin within 5 minutes. This interview is "
                "marked MISSED."
                if participant == "candidate"
                else "The candidate did not rejoin within 5 minutes. "
                "The interview is MISSED."
            )
        elif participant == "candidate" and company_expired:
            message = (
                "The company couldn't rejoin the interview. You can now "
                "leave this room. The company will contact you."
            )
        elif participant == "company" and candidate_expired:
            message = (
                "The candidate did not rejoin within 5 minutes. "
                "The interview is MISSED."
            )
        elif show_countdown:
            disconnected_label = (
                "Company" if selected_participant == "company" else "Candidate"
            )
            message = (
                f"{disconnected_label} disconnected. Wait up to 5 minutes "
                "for them to rejoin."
            )

        own_cycle = (
            candidate_cycle if participant == "candidate" else company_cycle
        )
        can_rejoin = (
            interview.status == HRInterview.InterviewStatus.IN_PROGRESS
            and own_cycle["deadline"] is not None
            and not HRInterviewService._disconnect_cycle_expired(
                own_cycle,
                now,
            )
            and not (
                participant == "candidate" and company_expired
            )
            and HRInterviewService.both_attended_within_initial_grace(
                interview
            )
            and now < interview.scheduled_end_at
        )
        return {
            "scheduled_end_at": interview.scheduled_end_at,
            "disconnect_active": disconnect_active,
            "disconnected_participant": selected_participant,
            "disconnect_started_at": (
                selected_cycle["started_at"] if selected_cycle else None
            ),
            "disconnect_deadline": deadline,
            "disconnect_grace_expired": deadline_expired,
            "disconnect_grace_expired_at": (
                selected_cycle["expired_at"] if selected_cycle else None
            ),
            "can_leave": can_leave,
            "can_rejoin": can_rejoin,
            "can_contact_company": (
                participant == "candidate"
                and (
                    candidate_contact_eligible
                    or initial_no_show_contact_eligible
                )
            ),
            "can_reschedule": (
                participant == "company" and company_reschedule_eligible
            ),
            "show_disconnect_countdown": show_countdown,
            "disconnect_message": message,
        }

    @staticmethod
    def start_disconnect_grace(interview, participant, disconnected_at):
        last_joined_at = getattr(interview, f"{participant}_last_joined_at")
        last_left_at = getattr(interview, f"{participant}_left_at")
        if (
            last_joined_at is None
            or last_left_at != disconnected_at
            or disconnected_at < last_joined_at
        ):
            return None
        if (
            interview.status != HRInterview.InterviewStatus.IN_PROGRESS
            or not HRInterviewService.both_attended_within_initial_grace(
                interview
            )
            or disconnected_at >= interview.scheduled_end_at
        ):
            return None

        if participant == "candidate":
            company_cycle = HRInterviewService._get_disconnect_cycle(
                interview,
                "company",
            )
            company_deadline = company_cycle["deadline"]
            if (
                company_deadline is not None
                and disconnected_at >= company_deadline
            ):
                return None
            if (
                interview.candidate_leave_granted_at is not None
                and disconnected_at >= interview.candidate_leave_granted_at
                and HRInterviewService._disconnect_cycle_expired(
                    company_cycle,
                    disconnected_at,
                )
            ):
                return None

        migrated_fields = HRInterviewService._migrate_legacy_disconnect_cycle(
            interview
        )
        cycle = HRInterviewService._get_disconnect_cycle(interview, participant)
        if cycle["deadline"] is not None:
            return None

        deadline = disconnected_at + HRInterviewService.DISCONNECT_GRACE_PERIOD
        started_field, deadline_field, expired_field = (
            HRInterviewService._disconnect_field_names(participant)
        )
        setattr(interview, started_field, disconnected_at)
        setattr(interview, deadline_field, deadline)
        setattr(interview, expired_field, None)
        HRInterviewService._sync_legacy_disconnect_projection(
            interview,
            preferred=participant,
        )
        interview._disconnect_update_fields = list(
            dict.fromkeys(
                migrated_fields
                + [
                    started_field,
                    deadline_field,
                    expired_field,
                    "disconnect_participant",
                    "disconnect_started_at",
                    "disconnect_deadline",
                    "disconnect_grace_expired_at",
                ]
            )
        )

        def enqueue_expiry():
            from company_app.tasks import expire_hr_interview_disconnect

            try:
                expire_hr_interview_disconnect.apply_async(
                    args=(interview.pk, participant, deadline.isoformat()),
                    eta=deadline,
                    retry=True,
                    retry_policy={
                        "max_retries": 3,
                        "interval_start": 0,
                        "interval_step": 0.2,
                        "interval_max": 1,
                    },
                )
            except Exception:
                logger.exception(
                    "Failed to queue HR interview disconnect expiry: "
                    "interview_id=%s participant=%s deadline=%s",
                    interview.pk,
                    participant,
                    deadline.isoformat(),
                )

        transaction.on_commit(enqueue_expiry, robust=True)
        return deadline

    @staticmethod
    def resolve_disconnect_on_join(interview, participant, joined_at):
        migrated_fields = HRInterviewService._migrate_legacy_disconnect_cycle(
            interview
        )
        cycle = HRInterviewService._get_disconnect_cycle(interview, participant)
        if (
            cycle["started_at"] is None
            or cycle["deadline"] is None
            or joined_at <= cycle["started_at"]
        ):
            return migrated_fields

        deadline = cycle["deadline"]
        started_field, deadline_field, expired_field = (
            HRInterviewService._disconnect_field_names(participant)
        )
        changed_fields = list(migrated_fields)
        if joined_at < deadline:
            setattr(interview, started_field, None)
            setattr(interview, deadline_field, None)
            setattr(interview, expired_field, None)
            changed_fields.extend(
                [started_field, deadline_field, expired_field]
            )
            if interview.disconnect_participant == participant:
                (
                    interview.disconnect_participant,
                    interview.disconnect_started_at,
                    interview.disconnect_deadline,
                    interview.disconnect_grace_expired_at,
                ) = (None, None, None, None)
            if (
                participant == "candidate"
                and interview.company_leave_granted_at == deadline
            ):
                interview.company_leave_granted_at = None
                changed_fields.append("company_leave_granted_at")
                if interview.status == HRInterview.InterviewStatus.MISSED:
                    interview.status = HRInterview.InterviewStatus.IN_PROGRESS
                    changed_fields.append("status")
            elif (
                participant == "company"
                and interview.candidate_leave_granted_at == deadline
            ):
                interview.candidate_leave_granted_at = None
                changed_fields.append("candidate_leave_granted_at")
        else:
            setattr(interview, expired_field, deadline)
            changed_fields.append(expired_field)
            if participant == "company":
                if interview.candidate_leave_granted_at is None:
                    interview.candidate_leave_granted_at = deadline
                    changed_fields.append("candidate_leave_granted_at")
            else:
                if interview.company_leave_granted_at is None:
                    interview.company_leave_granted_at = deadline
                    changed_fields.append("company_leave_granted_at")
                if interview.status == HRInterview.InterviewStatus.IN_PROGRESS:
                    interview.status = HRInterview.InterviewStatus.MISSED
                    changed_fields.append("status")

        changed_fields.extend(
            HRInterviewService._sync_legacy_disconnect_projection(
                interview,
                preferred=(
                    None
                    if getattr(interview, deadline_field) is None
                    else participant
                ),
            )
        )
        return list(dict.fromkeys(changed_fields))

    @staticmethod
    @transaction.atomic
    def expire_disconnect_grace(
        interview_id,
        participant=None,
        expected_deadline=None,
        now=None,
    ):
        now = now or timezone.now()
        interview = HRInterviewRepository.get_interview_for_update(
            interview_id
        )
        if interview is None:
            return False

        participants = (
            (participant,)
            if participant is not None
            else ("candidate", "company")
        )
        for current_participant in participants:
            cycle = HRInterviewService._get_disconnect_cycle(
                interview,
                current_participant,
            )
            deadline = cycle["deadline"]
            if (
                deadline is None
                or cycle["started_at"] is None
                or cycle["expired_at"] is not None
                or (expected_deadline is not None and deadline != expected_deadline)
                or now < deadline
            ):
                continue
            if interview.status in (
                HRInterview.InterviewStatus.COMPLETED,
                HRInterview.InterviewStatus.CANCELLED,
            ):
                continue
            if (
                current_participant == "company"
                and interview.status == HRInterview.InterviewStatus.MISSED
            ):
                continue

            _, _, expired_field = HRInterviewService._disconnect_field_names(
                current_participant
            )
            setattr(interview, expired_field, deadline)
            update_fields = [expired_field, "updated_at"]
            if current_participant == "company":
                if interview.candidate_leave_granted_at is None:
                    interview.candidate_leave_granted_at = deadline
                    update_fields.append("candidate_leave_granted_at")
            else:
                if interview.company_leave_granted_at is None:
                    interview.company_leave_granted_at = deadline
                    update_fields.append("company_leave_granted_at")
                if interview.status == HRInterview.InterviewStatus.IN_PROGRESS:
                    interview.status = HRInterview.InterviewStatus.MISSED
                    update_fields.append("status")

            if interview.disconnect_participant == current_participant:
                interview.disconnect_grace_expired_at = deadline
                update_fields.append("disconnect_grace_expired_at")
            HRInterviewRepository.save_interview(
                interview,
                update_fields=list(dict.fromkeys(update_fields)),
            )
            logger.info(
                "HR interview disconnect grace expired: interview_id=%s "
                "participant=%s deadline=%s status=%s",
                interview.id,
                current_participant,
                deadline.isoformat(),
                interview.status,
            )
            def enqueue_access_enforcement():
                from company_app.tasks import (
                    enforce_hr_interview_disconnect_access,
                )

                try:
                    enforce_hr_interview_disconnect_access.apply_async(
                        args=(
                            interview.pk,
                            current_participant,
                            deadline.isoformat(),
                        ),
                        retry=True,
                        retry_policy={
                            "max_retries": 3,
                            "interval_start": 0,
                            "interval_step": 0.2,
                            "interval_max": 1,
                        },
                    )
                except Exception:
                    logger.exception(
                        "Failed to queue HR interview LiveKit access "
                        "enforcement: interview_id=%s participant=%s "
                        "deadline=%s",
                        interview.pk,
                        current_participant,
                        deadline.isoformat(),
                    )

            transaction.on_commit(
                enqueue_access_enforcement,
                robust=True,
            )
            return True
        return False

    @staticmethod
    def remove_expired_disconnect_participants(
        interview_id,
        participant,
        expected_deadline=None,
    ):
        interview = HRInterviewRepository.get_interview_by_id(interview_id)
        if interview is None:
            return False

        cycle = HRInterviewService._get_disconnect_cycle(
            interview,
            participant,
        )
        if (
            cycle["expired_at"] is None
            or (
                expected_deadline is not None
                and cycle["deadline"] != expected_deadline
            )
        ):
            return False

        room_name = LiveKitService.get_hr_interview_room_name(
            interview.id,
            interview.session_id,
        )
        if participant == "candidate":
            identities = (
                f"candidate-{interview.application.candidate_id}",
                f"company-{interview.application.job.company.user_id}",
            )
        else:
            identities = (
                f"company-{interview.application.job.company.user_id}",
            )

        for identity in identities:
            LiveKitService.remove_participant(room_name, identity)
        return True

    @staticmethod
    def process_scheduled_interview_expiries(
        now=None,
        grace_period_minutes=5,
        processing_buffer_minutes=5,
    ):
        now = now or timezone.now()
        missed_count = 0
        hr_no_show_count = 0
        disconnect_expired_count = 0
        cutoff = now - timedelta(minutes=processing_buffer_minutes)

        for interview_id in (
            HRInterviewRepository.get_scheduled_interview_ids_due_before(
                cutoff
            )
        ):
            with transaction.atomic():
                interview = HRInterviewRepository.get_interview_for_update(
                    interview_id,
                    statuses=[HRInterview.InterviewStatus.SCHEDULED],
                )
                if interview is None:
                    continue
                # Revalidate the selected row after locking; the schedule may have changed.
                deadline = interview.scheduled_at + timedelta(
                    minutes=grace_period_minutes
                )
                if (
                    interview.status != HRInterview.InterviewStatus.SCHEDULED
                    or interview.scheduled_at > cutoff
                    or now < deadline
                ):
                    continue
                if HRInterviewService.update_initial_attendance_status(
                    interview,
                    now=now,
                    grace_period_minutes=grace_period_minutes,
                ):
                    HRInterviewRepository.save_interview(
                        interview,
                        update_fields=["status", "updated_at"],
                    )
                    if interview.status == HRInterview.InterviewStatus.MISSED:
                        missed_count += 1
                    elif (
                        interview.status
                        == HRInterview.InterviewStatus.HR_NO_SHOW
                    ):
                        hr_no_show_count += 1
                continue

        for interview_id in (
            HRInterviewRepository.get_disconnect_interview_ids_due_by(now)
        ):
            for participant in ("candidate", "company"):
                if HRInterviewService.expire_disconnect_grace(
                    interview_id=interview_id,
                    participant=participant,
                    now=now,
                ):
                    disconnect_expired_count += 1

        logger.info(
            "HR interview expiry processing complete: MISSED=%s, "
            "HR_NO_SHOW=%s, disconnect_expired=%s",
            missed_count,
            hr_no_show_count,
            disconnect_expired_count,
        )
        return {
            "missed": missed_count,
            "hr_no_show": hr_no_show_count,
            "disconnect_expired": disconnect_expired_count,
        }
    
    @staticmethod
    @transaction.atomic
    def cancel_interview(
        company,
        application_id,
        cancellation_reason,
        cancellation_note="",
    ):
        if not company:
            raise NotFound("Company profile not found.")

        interview = (
            HRInterviewRepository.get_interview_for_company_application_for_update(
                application_id=application_id,
                company=company,
                related=True,
            )
        )

        if not interview:
            raise NotFound("HR interview not found.")

        if interview.status != HRInterview.InterviewStatus.SCHEDULED:
            raise ValidationError(
                "Only scheduled HR interviews can be cancelled."
            )

        valid_reasons = dict(
            HRInterview.CancellationReason.choices
        )

        if cancellation_reason not in valid_reasons:
            raise ValidationError("Invalid cancellation reason.")

        if (
            cancellation_reason
            == HRInterview.CancellationReason.OTHER
            and not cancellation_note.strip()
        ):
            raise ValidationError(
                "Please provide a cancellation note for Other."
            )

        interview.status = HRInterview.InterviewStatus.CANCELLED
        interview.cancellation_reason = cancellation_reason
        interview.cancellation_note = cancellation_note.strip()
        interview.cancelled_at = timezone.now()

        HRInterviewRepository.save_interview(
            interview,
            update_fields=[
                "status",
                "cancellation_reason",
                "cancellation_note",
                "cancelled_at",
                "updated_at",
            ],
        )

        reason_label = valid_reasons[cancellation_reason]

        message = (
            f"Your HR interview for {interview.application.job.title} "
            f"has been cancelled. Reason: {reason_label}."
        )

        if cancellation_note.strip():
            message += f" Note: {cancellation_note.strip()}"

        NotificationService.create_notification(
            user=interview.application.candidate.user,
            notification_type=(
                Notification.NotificationType.HR_INTERVIEW_CANCELLED
            ),
            title="HR Interview Cancelled",
            message=message,
        )
        
        
        
        candidate_name = interview.application.candidate.first_name

        interview_datetime = timezone.localtime(
            interview.scheduled_at
        ).strftime("%d %B %Y, %I:%M %p")

        reason_label = valid_reasons[cancellation_reason]

        email_message = (
            f"Hello {candidate_name},\n\n"
            f"Your HR interview for "
            f"{interview.application.job.title} has been cancelled.\n\n"
            f"Original Interview Date: {interview_datetime}\n"
            f"Duration: {interview.duration} minutes\n"
            f"Cancellation Reason: {reason_label}\n"
        )

        if cancellation_note.strip():
            email_message += (
                f"Additional Details: {cancellation_note.strip()}\n"
            )

        email_message += (
            "\nWe apologize for any inconvenience caused.\n\n"
            "Regards,\n"
            "HireFlow Team"
        )

        HRInterviewService.send_hr_interview_email(
            recipient_email=interview.application.candidate.user.email,
            subject="HireFlow - HR Interview Cancelled",
            message=email_message,
        )


        return interview
    
    
    
    @staticmethod
    @transaction.atomic
    def submit_report(company, application_id, report_data):

        if not company:
            raise NotFound("Company profile not found.")

        interview = (
            HRInterviewRepository.get_interview_for_company_application_for_update(
                application_id=application_id,
                company=company,
            )
        )

        if not interview:
            raise NotFound("HR interview not found.")

        if interview.disconnect_participant is not None:
            raise ValidationError(
                "Interview cannot be completed while disconnect state is active."
            )

        if (
            interview.status == HRInterview.InterviewStatus.COMPLETED
            or interview.report_status
            == HRInterview.ReportStatus.SUBMITTED
        ):
            raise ValidationError(
                "HR interview report has already been submitted."
            )

        if interview.status not in (
            HRInterview.InterviewStatus.SCHEDULED,
            HRInterview.InterviewStatus.HR_NO_SHOW,
            HRInterview.InterviewStatus.MISSED,
            HRInterview.InterviewStatus.IN_PROGRESS,
        ):
            raise ValidationError(
                "Report can only be submitted for active interviews."
            )

        if interview.candidate_joined_at is None:
            raise ValidationError(
                {
                    "candidate_joined_at": (
                        "Candidate attendance must be confirmed "
                        "before submitting the report."
                    )
                }
            )

        if interview.company_joined_at is None:
            raise ValidationError(
                {
                    "company_joined_at": (
                        "Company attendance must be confirmed "
                        "before submitting the report."
                    )
                }
            )

        interview.result = report_data["result"]
        interview.technical_skills_rating = (
            report_data["technical_skills_rating"]
        )
        interview.communication_rating = (
            report_data["communication_rating"]
        )
        interview.problem_solving_rating = (
            report_data["problem_solving_rating"]
        )
        interview.feedback = report_data["feedback"].strip()
        interview.strengths = report_data["strengths"].strip()
        interview.areas_for_improvement = (
            report_data["areas_for_improvement"].strip()
        )
        interview.additional_notes = (
            report_data.get("additional_notes", "").strip()
        )
        interview.report_status = HRInterview.ReportStatus.SUBMITTED
        interview.status = HRInterview.InterviewStatus.COMPLETED

        HRInterviewRepository.save_interview(
            interview,
            update_fields=[
                "result",
                "technical_skills_rating",
                "communication_rating",
                "problem_solving_rating",
                "feedback",
                "strengths",
                "areas_for_improvement",
                "additional_notes",
                "report_status",
                "status",
                "updated_at",
            ],
        )

        NotificationService.create_notification(
            user=interview.application.candidate.user,
            notification_type=(
                Notification.NotificationType.HR_INTERVIEW_REPORT_READY
            ),
            title="HR Interview Report Ready",
            message=(
                "Your HR Interview report is ready. You can now view it "
                "in your application."
            ),
        )

        return interview
  
    
    
    
    
    
    @staticmethod
    def send_hr_interview_email(
        recipient_email,
        subject,
        message,
    ):
        try:
            send_mail(
                subject=subject,
                message=message,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[recipient_email],
                fail_silently=False,
            )
        except Exception:
            logger.exception(
                "Failed to send HR interview email to %s",
                recipient_email,
            )





    @staticmethod
    def generate_company_interview_token(
        company,
        interview_id,
        participant_identity,
        participant_name,
    ):
        if not company:
            raise NotFound("Company profile not found.")

        interview = HRInterviewRepository.get_interview_for_company(
            interview_id=interview_id,
            company=company,
        )

        if not interview:
            raise NotFound("HR interview not found.")

        token_ttl = HRInterviewService.validate_room_join(
            interview,
            participant="company",
        )

        livekit_url = os.getenv("LIVEKIT_URL")

        if not livekit_url:
            raise ValidationError(
                "LiveKit server URL is not configured."
            )

        room_name = LiveKitService.get_hr_interview_room_name(
            interview.id,
            interview.session_id,
        )

        try:
            token = LiveKitService.generate_token(
                room_name=room_name,
                identity=participant_identity,
                participant_name=participant_name,
                ttl=token_ttl,
                session_id=interview.session_id,
            )
        except ValueError as error:
            raise ValidationError(str(error))

        return {
            "token": token,
            "url": livekit_url,
            "room_name": room_name,
            "scheduled_at": interview.scheduled_at,
            "candidate_joined_at": interview.candidate_joined_at,
            "company_joined_at": interview.company_joined_at,
            "status": interview.status,
            **HRInterviewService.get_disconnect_state(
                interview,
                participant="company",
            ),
        }
