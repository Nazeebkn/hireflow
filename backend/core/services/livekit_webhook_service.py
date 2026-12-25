
import re
import logging

from datetime import datetime, timedelta, timezone as dt_timezone

from django.db import transaction
from django.utils import timezone

from company_app.models import HRInterview
from company_app.repositories.hr_interview.hr_interview_repository import (
    HRInterviewRepository,
)
from company_app.services.hr_interview.hr_interview_service import (
    HRInterviewService,
)
from core.services.livekit_service import LiveKitService


logger = logging.getLogger(__name__)


class LiveKitWebhookService:

    @staticmethod
    def process_event(event):
        event_type = event.event

        if event_type not in (
            "participant_joined",
            "participant_left",
        ):
            logger.info(
                "Ignoring LiveKit event: %s",
                event_type,
            )
            return

        if not event.room or not event.participant:
            logger.warning("Webhook missing room or participant.")
            return

        event_id = event.id

        if not event_id:
            logger.error("LiveKit webhook event has no ID.")
            return

        room_name = event.room.name
        participant_identity = event.participant.identity

        logger.warning(
            "LIVEKIT WEBHOOK DEBUG | event=%s | room=%s | identity=%s",
            event_type,
            room_name,
            participant_identity,
        )

        room_match = re.fullmatch(
            r"hr-interview-(\d+)(?:-([0-9a-fA-F-]{36}))?",
            room_name,
        )

        if not room_match:
            logger.warning("Unknown LiveKit room: %s", room_name)
            return

        interview_id = int(room_match.group(1))
        room_session_id = room_match.group(2)

        if participant_identity.startswith("candidate-"):
            participant_type = "candidate"
        elif participant_identity.startswith("company-"):
            participant_type = "company"
        else:
            logger.warning(
                "Unknown participant identity: %s",
                participant_identity,
            )
            return

        event_timestamp = datetime.fromtimestamp(
            event.created_at,
            tz=dt_timezone.utc,
        )

        with transaction.atomic():

            interview = HRInterviewRepository.get_interview_for_update(
                interview_id,
                statuses=[
                    HRInterview.InterviewStatus.SCHEDULED,
                    HRInterview.InterviewStatus.HR_NO_SHOW,
                    HRInterview.InterviewStatus.MISSED,
                    HRInterview.InterviewStatus.IN_PROGRESS,
                ],
            )

            if not interview:
                logger.warning(
                    "Active HRInterview not found: %s",
                    interview_id,
                )
                return

            participant_session_id = getattr(
                event.participant,
                "metadata",
                "",
            )
            if interview.session_id is not None:
                expected_session_id = str(interview.session_id)
                if (
                    room_session_id != expected_session_id
                    or participant_session_id != expected_session_id
                ):
                    logger.info(
                        "Stale HR interview session webhook ignored: "
                        "interview_id=%s event_id=%s",
                        interview.id,
                        event_id,
                    )
                    return
            else:
                if room_session_id is not None:
                    logger.info(
                        "Versioned HR interview webhook has no active session: "
                        "interview_id=%s event_id=%s",
                        interview.id,
                        event_id,
                    )
                    return
                earliest_session_event = interview.scheduled_at
                if participant_type == "company":
                    earliest_session_event -= timedelta(minutes=10)
                # LiveKit event timestamps have whole-second precision.
                earliest_session_event -= timedelta(seconds=1)
                if (
                    event_timestamp < earliest_session_event
                    or event_timestamp > interview.scheduled_end_at
                ):
                    logger.info(
                        "Out-of-window legacy HR interview webhook ignored: "
                        "interview_id=%s event_id=%s",
                        interview.id,
                        event_id,
                    )
                    return

            if event_type == "participant_joined":
                HRInterviewService.persist_disconnect_timeouts_before_join(
                    interview,
                    event_timestamp,
                )

            if (
                event_type == "participant_joined"
                and HRInterviewService.should_reject_livekit_join(
                    interview,
                    event_timestamp,
                )
            ):
                logger.warning(
                    "Rejecting participant join after HR interview timeout: "
                    "interview_id=%s participant=%s event_id=%s",
                    interview.id,
                    participant_type,
                    event_id,
                )
                transaction.on_commit(
                    lambda: LiveKitService.remove_participant(
                        room_name,
                        participant_identity,
                    )
                )
                return

            if not HRInterviewRepository.record_livekit_webhook_event(
                event_id=event_id,
                event_type=event_type,
                room_name=room_name,
            ):
                logger.info(
                    "Duplicate LiveKit event ignored: %s",
                    event_id,
                )
                return

            if participant_type == "candidate":
                joined_field = "candidate_joined_at"
                last_joined_field = "candidate_last_joined_at"
                left_field = "candidate_left_at"
            else:
                joined_field = "company_joined_at"
                last_joined_field = "company_last_joined_at"
                left_field = "company_left_at"

            update_fields = [
                joined_field,
                last_joined_field,
                left_field,
                "updated_at",
            ]

            if event_type == "participant_joined":

                first_joined = getattr(
                    interview,
                    joined_field,
                )

                last_joined = getattr(
                    interview,
                    last_joined_field,
                )

                if (
                    first_joined is None
                    or event_timestamp < first_joined
                ):
                    setattr(
                        interview,
                        joined_field,
                        event_timestamp,
                    )

                if (
                    last_joined is None
                    or event_timestamp > last_joined
                ):
                    setattr(
                        interview,
                        last_joined_field,
                        event_timestamp,
                    )

                for field in HRInterviewService.resolve_disconnect_on_join(
                    interview,
                    participant_type,
                    event_timestamp,
                ):
                    if field not in update_fields:
                        update_fields.append(field)

                if HRInterviewService.update_initial_attendance_status(
                    interview,
                    now=timezone.now(),
                ):
                    update_fields.append("status")

                pending_disconnects = []
                for pending_participant in ("candidate", "company"):
                    pending_left = getattr(
                        interview,
                        f"{pending_participant}_left_at",
                    )
                    pending_join = getattr(
                        interview,
                        f"{pending_participant}_last_joined_at",
                    )
                    if (
                        pending_left is not None
                        and pending_join is not None
                        and pending_left >= pending_join
                    ):
                        pending_disconnects.append(
                            (pending_participant, pending_left)
                        )

                for pending_participant, pending_left in sorted(
                    pending_disconnects,
                    key=lambda pending: pending[1],
                ):
                    disconnect_deadline = (
                        HRInterviewService.start_disconnect_grace(
                            interview,
                            pending_participant,
                            pending_left,
                        )
                    )
                    if disconnect_deadline is None:
                        continue

                    update_fields.extend(
                        getattr(
                            interview,
                            "_disconnect_update_fields",
                            [],
                        )
                    )
                    logger.info(
                        "HR interview disconnect grace started: "
                        "interview_id=%s participant=%s "
                        "disconnected_at=%s deadline=%s",
                        interview.id,
                        pending_participant,
                        pending_left.isoformat(),
                        disconnect_deadline.isoformat(),
                    )

            elif event_type == "participant_left":

                last_left = getattr(
                    interview,
                    left_field,
                )

                if (
                    last_left is None
                    or event_timestamp > last_left
                ):
                    setattr(
                        interview,
                        left_field,
                        event_timestamp,
                    )
                    last_joined = getattr(interview, last_joined_field)
                    if (
                        last_joined is not None
                        and event_timestamp >= last_joined
                    ):
                        disconnect_deadline = (
                            HRInterviewService.start_disconnect_grace(
                                interview,
                                participant_type,
                                event_timestamp,
                            )
                        )
                        if disconnect_deadline is not None:
                            update_fields.extend(
                                getattr(
                                    interview,
                                    "_disconnect_update_fields",
                                    [],
                                )
                            )
                            logger.info(
                                "HR interview disconnect grace started: "
                                "interview_id=%s participant=%s "
                                "disconnected_at=%s deadline=%s",
                                interview.id,
                                participant_type,
                                event_timestamp.isoformat(),
                                disconnect_deadline.isoformat(),
                            )

            HRInterviewRepository.save_interview(
                interview,
                update_fields=update_fields,
            )

        logger.info(
            "HRInterview %s: %s %s processed. Event ID: %s",
            interview_id,
            participant_type,
            event_type,
            event_id,
        )
