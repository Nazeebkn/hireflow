import logging

from candidate_app.services.ai.resume_screening_service import (
    ResumeScreeningService,
)
from candidate_app.repositories.ai.resume_screening_repository import (
    ResumeScreeningRepository,
)
from company_app.models import AIInterview, JobApplication
from subscription_app.services.subscription.subscription_service import (
    SubscriptionService,
)


logger = logging.getLogger(__name__)


def _get_resume_screening_error_category(error):
    response = getattr(error, "response", None)
    status_codes = (
        getattr(error, "status_code", None),
        getattr(error, "code", None),
        getattr(response, "status_code", None),
    )

    error_text = str(error).lower()
    quota_indicators = (
        "quota",
        "too_many_requests",
        "429",
        "resource_exhausted",
        "rate limit",
        "rate_limit",
    )

    if any(str(code) == "429" for code in status_codes) or any(
        indicator in error_text
        for indicator in quota_indicators
    ):
        return "QUOTA_ERROR"

    return "OTHER_ERROR"


def run_resume_screening(application_id):

    try:
        application = JobApplication.objects.get(
            id=application_id
        )

        existing_screening = (
            ResumeScreeningRepository.get_screening_by_application(
                application
            )
        )
        if existing_screening:
            return existing_screening

        if not SubscriptionService.has_valid_subscription_for_company(
            application.job.company_id
        ):
            ResumeScreeningRepository.mark_screening_not_processed(
                application
            )
            return None

        ResumeScreeningService.screen_resume(
            application
        )

    except Exception as exc:
        logger.exception(
            "Resume screening failed for application %s.",
            application_id,
        )

        error_category = _get_resume_screening_error_category(exc)

        application = JobApplication.objects.filter(
            id=application_id
        ).first()

        if application:
            application.resume_screening_error = error_category

            update_fields = [
                "resume_screening_error",
                "updated_at",
            ]
            if not AIInterview.objects.filter(
                application_id=application_id
            ).exists():
                application.status = (
                    JobApplication.ApplicationStatus.APPLIED
                )
                update_fields.append("status")

            application.save(
                update_fields=update_fields
            )