import os
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from rest_framework.exceptions import NotFound, ValidationError

from company_app.models import HRInterview
from company_app.services.hr_interview.hr_interview_service import (
    HRInterviewService,
)
from core.services.livekit_service import LiveKitService

from candidate_app.repositories.hr_interview.candidate_hr_interview_repository import (
    CandidateHRInterviewRepository,
)


class CandidateHRInterviewService:

    @staticmethod
    def get_candidate_hr_interviews(candidate):

        if not candidate:
            raise NotFound("Candidate profile not found.")

        return CandidateHRInterviewRepository.get_candidate_hr_interviews(
            candidate
        )



    @staticmethod
    def generate_candidate_interview_token(
        candidate,
        interview_id,
    ):
        if not candidate:
            raise NotFound("Candidate profile not found.")

        interview = (
            CandidateHRInterviewRepository
            .get_interview_for_candidate(
                interview_id=interview_id,
                candidate=candidate,
            )
        )

        if not interview:
            raise NotFound("HR interview not found.")

        token_ttl = HRInterviewService.validate_room_join(
            interview,
            participant="candidate",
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

        participant_name = (
            f"{candidate.first_name} {candidate.last_name}"
        ).strip() or "Candidate"

        try:
            token = LiveKitService.generate_token(
                room_name=room_name,
                identity=f"candidate-{candidate.id}",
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
                participant="candidate",
            ),
        }





    @staticmethod
    def contact_company(candidate, interview_id):
        if not candidate:
            raise NotFound("Candidate profile not found.")

        interview = (
            CandidateHRInterviewRepository.get_interview_for_contact(
                interview_id=interview_id,
                candidate=candidate,
            )
        )

        if not interview:
            raise NotFound("HR interview not found.")

        if interview.contact_company_email_sent_at:
            raise ValidationError(
                "Contact email has already been sent for this interview."
            )

        disconnect_state = HRInterviewService.get_disconnect_state(
            interview,
            participant="candidate",
        )
        if not disconnect_state["can_contact_company"]:
            raise ValidationError("This interview is not available.")

        company_cycle = HRInterviewService._get_disconnect_cycle(
            interview,
            "company",
        )
        company_disconnect_expired = (
            HRInterviewService._disconnect_cycle_expired(
                company_cycle,
                timezone.now(),
            )
        )
        if not company_disconnect_expired:
            deadline = interview.scheduled_at + timedelta(minutes=5)
            if (
                not interview.candidate_joined_at
                or interview.candidate_joined_at > deadline
            ):
                raise ValidationError(
                    "You must have joined within the 5-minute grace period."
                )
            if interview.company_joined_at:
                raise ValidationError(
                    "The company has already joined the interview."
                )
        elif (
            not interview.candidate_joined_at
            or not interview.company_joined_at
            or not HRInterviewService.both_attended_within_initial_grace(
                interview
            )
        ):
            raise ValidationError(
                "Both participants must have joined within the initial "
                "grace period."
            )

        company_email = interview.application.job.company.user.email

        if not company_email:
            raise ValidationError("Company email is not available.")

        candidate_name = (
            f"{candidate.first_name} {candidate.last_name}"
        ).strip()

        job_title = interview.application.job.title

        subject = "HR Interview - Follow-up Required"
        incident_message = (
            "The company representative disconnected and did not rejoin "
            "within the 5-minute grace period."
            if company_disconnect_expired
            else (
                "The scheduled HR interview was not attended by the HR "
                "representative within the 5-minute grace period."
            )
        )
        message = (
            "Hello HR Team,\n\n"
            f"{incident_message}\n\n"
            "Interview Details:\n"
            f"Candidate Name: {candidate_name}\n"
            f"Job Position: {job_title}\n"
            f"Scheduled Date & Time: "
            f"{timezone.localtime(interview.scheduled_at).strftime('%d %b %Y, %I:%M %p')}\n\n"
            "Please contact the candidate and arrange a new interview schedule.\n\n"
            "Regards,\n"
            "HireFlow - Recruitment Platform"
        )

        # Atomically claim the email request.
        claimed = (
            CandidateHRInterviewRepository.claim_contact_company_email(
                interview_id=interview.id,
            )
        )

        if not claimed:
            raise ValidationError(
                "Contact email has already been sent for this interview."
            )

        try:
            sent = send_mail(
                subject=subject,
                message=message,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[company_email],
                fail_silently=False,
            )

            if sent != 1:
                raise Exception("Email was not sent.")

        except Exception:
            CandidateHRInterviewRepository.release_contact_company_email_claim(
                interview_id=interview.id,
            )

            raise ValidationError(
                "Unable to send contact email. Please try again."
            )

        return {
            "message": "Company has been notified successfully.",
            "company_email": company_email,
        }
