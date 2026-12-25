
from datetime import timedelta
import logging
import time

from aiohttp import ClientError
from livekit.api.twirp_client import TwirpError
from celery import shared_task
from django.conf import settings
from django.core.mail import EmailMessage
from django.db import transaction
from django.utils import timezone

from candidate_app.models import Notification
from candidate_app.services.notification.notification_service import (
    NotificationService,
)
from company_app.models import OfferEmailDelivery, OfferLetter
from company_app.serializers.offer_letter.offer_letter_serializer import (
    OfferLetterWriteSerializer,
)
from company_app.services.offer_letter.offer_letter_pdf_service import (
    get_offer_pdf_bytes,
)
from company_app.services.offer_letter.offer_letter_service import (
    OfferLetterService,
)


logger = logging.getLogger(__name__)

GRACE_PERIOD_MINUTES = 5
PROCESSING_BUFFER_MINUTES = 5


@shared_task
def process_hr_interview_no_shows():
    from company_app.services.hr_interview.hr_interview_service import (
        HRInterviewService,
    )

    return HRInterviewService.process_scheduled_interview_expiries(
        grace_period_minutes=GRACE_PERIOD_MINUTES,
        processing_buffer_minutes=PROCESSING_BUFFER_MINUTES,
    )


@shared_task(acks_late=True, reject_on_worker_lost=True)
def expire_hr_interview_disconnect(
    interview_id,
    participant,
    expected_deadline,
):
    from datetime import datetime

    from company_app.services.hr_interview.hr_interview_service import (
        HRInterviewService,
    )

    if isinstance(expected_deadline, str):
        expected_deadline = datetime.fromisoformat(expected_deadline)

    return HRInterviewService.expire_disconnect_grace(
        interview_id=interview_id,
        participant=participant,
        expected_deadline=expected_deadline,
    )


@shared_task(
    acks_late=True,
    reject_on_worker_lost=True,
    autoretry_for=(ClientError, TwirpError, TimeoutError),
    retry_backoff=True,
    retry_kwargs={"max_retries": 5},
)
def enforce_hr_interview_disconnect_access(
    interview_id,
    participant,
    expected_deadline,
):
    from datetime import datetime

    from company_app.services.hr_interview.hr_interview_service import (
        HRInterviewService,
    )

    if isinstance(expected_deadline, str):
        expected_deadline = datetime.fromisoformat(expected_deadline)

    return HRInterviewService.remove_expired_disconnect_participants(
        interview_id=interview_id,
        participant=participant,
        expected_deadline=expected_deadline,
    )


def _create_offer_delivery_notification(offer_id, request_id):
    try:
        offer = OfferLetter.objects.select_related(
            "candidate__user",
            "company",
            "job",
        ).get(pk=offer_id)
        NotificationService.create_notification(
            user=offer.candidate.user,
            notification_type=Notification.NotificationType.OFFER_LETTER_RECEIVED,
            title="Your offer letter is ready",
            message=(
                f"{offer.company.company_name} sent you an offer for "
                f"{offer.job.title}."
            ),
            action_url=f"/candidate/applications/{offer.application_id}",
        )
    except Exception as error:
        logger.warning(
            "offer_email_notification_failed",
            extra={
                "offer_id": offer_id,
                "request_id": request_id,
                "error_type": type(error).__name__,
            },
        )


def _set_offer_delivery_failure(delivery_id, status, message):
    with transaction.atomic():
        delivery = (
            OfferEmailDelivery.objects.select_for_update()
            .filter(pk=delivery_id)
            .first()
        )
        if delivery is None or delivery.status not in (
            OfferEmailDelivery.DeliveryStatus.PREPARING,
            OfferEmailDelivery.DeliveryStatus.SENDING,
        ):
            return None
        delivery.status = status
        delivery.failure_message = message
        delivery.save(
            update_fields=("status", "failure_message", "updated_at")
        )
        return delivery


@shared_task(acks_late=True)
def send_offer_email(delivery_id):
    task_started = time.perf_counter()
    email_attempted = False
    delivery = None

    try:
        with transaction.atomic():
            offer_id = (
                OfferEmailDelivery.objects.filter(pk=delivery_id)
                .values_list("offer_id", flat=True)
                .first()
            )
            if offer_id is None:
                return {"delivery_id": delivery_id, "status": "MISSING"}
            offer = (
                OfferLetter.objects.select_for_update(of=("self",))
                .select_related(
                    "application__hr_interview",
                    "candidate__user",
                    "company",
                    "job",
                )
                .get(pk=offer_id)
            )
            delivery = (
                OfferEmailDelivery.objects.select_for_update()
                .filter(pk=delivery_id)
                .first()
            )
            if delivery is None or delivery.status != OfferEmailDelivery.DeliveryStatus.PENDING:
                return {
                    "delivery_id": delivery_id,
                    "status": delivery.status if delivery else "MISSING",
                }

            if offer.status != OfferLetter.OfferStatus.DRAFT:
                delivery.status = OfferEmailDelivery.DeliveryStatus.FAILED
                delivery.failure_message = (
                    "The offer is no longer a draft and was not sent."
                )
                delivery.save(
                    update_fields=("status", "failure_message", "updated_at")
                )
                return {"delivery_id": delivery_id, "status": delivery.status}

            delivery.status = OfferEmailDelivery.DeliveryStatus.PREPARING
            delivery.attempt_count += 1
            delivery.last_attempt_at = timezone.now()
            delivery.failure_message = ""
            delivery.save(
                update_fields=(
                    "status",
                    "attempt_count",
                    "last_attempt_at",
                    "failure_message",
                    "updated_at",
                )
            )

        with transaction.atomic():
            offer_id = (
                OfferEmailDelivery.objects.filter(pk=delivery_id)
                .values_list("offer_id", flat=True)
                .first()
            )
            if offer_id is None:
                return {"delivery_id": delivery_id, "status": "MISSING"}
            offer = (
                OfferLetter.objects.select_for_update(of=("self",))
                .select_related(
                    "application__hr_interview",
                    "candidate__user",
                    "company",
                    "job",
                )
                .get(pk=offer_id)
            )
            delivery = (
                OfferEmailDelivery.objects.select_for_update()
                .get(pk=delivery_id)
            )
            if delivery.status != OfferEmailDelivery.DeliveryStatus.PREPARING:
                return {"delivery_id": delivery_id, "status": delivery.status}

            OfferLetterService._ensure_eligible(offer.application)
            serializer = OfferLetterWriteSerializer(
                instance=offer,
                data={},
                partial=True,
            )
            serializer.is_valid(raise_exception=True)
            pdf_content = get_offer_pdf_bytes(
                offer,
                allow_regeneration=True,
                request_id=delivery.request_id or None,
            )

            message = EmailMessage(
                subject=f"Employment Offer - {offer.job.title}",
                body=(
                    f"Dear {offer.candidate.first_name},\n\n"
                    f"Please find attached your employment offer from "
                    f"{offer.company.company_name}.\n\n"
                    "Regards,\n"
                    f"{offer.company.company_name}"
                ),
                from_email=settings.DEFAULT_FROM_EMAIL,
                to=[offer.candidate.user.email],
            )
            message.attach(
                f"offer-letter-{offer.pk}.pdf",
                pdf_content,
                "application/pdf",
            )
            delivery.status = OfferEmailDelivery.DeliveryStatus.SENDING
            delivery.save(update_fields=("status", "updated_at"))
            email_offer_id = offer.pk

        email_started = time.perf_counter()
        email_attempted = True
        sent_count = message.send(fail_silently=False)
        email_duration_ms = round(
            (time.perf_counter() - email_started) * 1000,
            2,
        )
        logger.info(
            "offer_email_delivery_attempt_complete",
            extra={
                "offer_id": email_offer_id,
                "request_id": delivery.request_id,
                "duration_ms": email_duration_ms,
                "sent_count": sent_count,
            },
        )
        if sent_count != 1:
            raise RuntimeError("Email backend did not confirm delivery.")

        with transaction.atomic():
            offer_id = (
                OfferEmailDelivery.objects.filter(pk=delivery_id)
                .values_list("offer_id", flat=True)
                .first()
            )
            if offer_id is None:
                return {"delivery_id": delivery_id, "status": "MISSING"}
            offer = OfferLetter.objects.select_for_update().get(pk=offer_id)
            delivery = (
                OfferEmailDelivery.objects.select_for_update()
                .get(pk=delivery_id)
            )
            if (
                delivery.status != OfferEmailDelivery.DeliveryStatus.SENDING
                or offer.status != OfferLetter.OfferStatus.DRAFT
            ):
                raise RuntimeError("Offer delivery state changed unexpectedly.")

            offer.status = OfferLetter.OfferStatus.SENT
            offer.sent_at = timezone.now()
            offer.save(update_fields=("status", "sent_at", "updated_at"))
            delivery.status = OfferEmailDelivery.DeliveryStatus.DELIVERED
            delivery.failure_message = ""
            delivery.save(
                update_fields=("status", "failure_message", "updated_at")
            )

        _create_offer_delivery_notification(email_offer_id, delivery.request_id)
        logger.info(
            "offer_email_delivery_complete",
            extra={
                "offer_id": email_offer_id,
                "request_id": delivery.request_id,
                "duration_ms": round(
                    (time.perf_counter() - task_started) * 1000,
                    2,
                ),
            },
        )
        return {"delivery_id": delivery_id, "status": delivery.status}

    except Exception as error:
        failure_status = (
            OfferEmailDelivery.DeliveryStatus.UNKNOWN
            if email_attempted
            else OfferEmailDelivery.DeliveryStatus.FAILED
        )
        failure_message = (
            "Email delivery could not be confirmed. Verify receipt before "
            "retrying."
            if email_attempted
            else "Offer preparation failed before email delivery. It is safe to retry."
        )
        failed_delivery = _set_offer_delivery_failure(
            delivery_id,
            failure_status,
            failure_message,
        )
        logger.warning(
            "offer_email_delivery_failed",
            extra={
                "offer_id": failed_delivery.offer_id if failed_delivery else None,
                "request_id": (
                    failed_delivery.request_id if failed_delivery else None
                ),
                "failure_status": failure_status,
                "error_type": type(error).__name__,
                "duration_ms": round(
                    (time.perf_counter() - task_started) * 1000,
                    2,
                ),
            },
        )
        return {"delivery_id": delivery_id, "status": failure_status}


@shared_task
def recover_offer_email_deliveries():
    stale_before = timezone.now() - timedelta(minutes=30)
    stale_preparation_ids = list(
        OfferEmailDelivery.objects.filter(
            status=OfferEmailDelivery.DeliveryStatus.PREPARING,
            updated_at__lt=stale_before,
        ).values_list("pk", flat=True)
    )
    OfferEmailDelivery.objects.filter(
        pk__in=stale_preparation_ids,
        status=OfferEmailDelivery.DeliveryStatus.PREPARING,
    ).update(
        status=OfferEmailDelivery.DeliveryStatus.FAILED,
        failure_message=(
            "Offer preparation did not finish. It is safe to retry."
        ),
        updated_at=timezone.now(),
    )

    stale_sending_ids = list(
        OfferEmailDelivery.objects.filter(
            status=OfferEmailDelivery.DeliveryStatus.SENDING,
            updated_at__lt=stale_before,
        ).values_list("pk", flat=True)
    )
    OfferEmailDelivery.objects.filter(
        pk__in=stale_sending_ids,
        status=OfferEmailDelivery.DeliveryStatus.SENDING,
    ).update(
        status=OfferEmailDelivery.DeliveryStatus.UNKNOWN,
        failure_message=(
            "Email delivery could not be confirmed. Verify receipt before "
            "retrying."
        ),
        updated_at=timezone.now(),
    )

    pending_ids = list(
        OfferEmailDelivery.objects.filter(
            status=OfferEmailDelivery.DeliveryStatus.PENDING,
        ).values_list("pk", flat=True)
    )
    for delivery_id in pending_ids:
        try:
            send_offer_email.delay(delivery_id)
        except Exception as error:
            logger.warning(
                "offer_email_delivery_dispatch_failed",
                extra={
                    "delivery_id": delivery_id,
                    "error_type": type(error).__name__,
                },
            )

    return {
        "pending_dispatched": len(pending_ids),
        "preparation_failed": len(stale_preparation_ids),
        "delivery_unknown": len(stale_sending_ids),
    }
