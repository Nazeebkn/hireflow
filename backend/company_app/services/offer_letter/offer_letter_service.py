import logging

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from company_app.models import (
    HRInterview,
    JobApplication,
    OfferEmailDelivery,
    OfferLetter,
)
from company_app.serializers.offer_letter.offer_letter_serializer import (
    OfferLetterWriteSerializer,
)
from company_app.services.offer_letter.offer_letter_pdf_service import (
    get_offer_pdf_checksum,
    get_offer_pdf_bytes,
    is_offer_pdf_current,
    save_offer_pdf,
)

logger = logging.getLogger(__name__)


class OfferLetterService:

    @staticmethod
    def _ensure_eligible(application):
        interview = getattr(application, "hr_interview", None)
        if (
            interview is None
            or interview.report_status != HRInterview.ReportStatus.SUBMITTED
            or interview.result != HRInterview.InterviewResult.HIRED
        ):
            raise ValidationError(
                "An offer can only be created for a candidate with a submitted "
                "HR Interview report and a HIRED result."
            )

    @staticmethod
    def _expire_overdue(queryset):
        queryset.filter(
            status=OfferLetter.OfferStatus.SENT,
            offer_expiry_date__lt=timezone.localdate(),
        ).update(
            status=OfferLetter.OfferStatus.EXPIRED,
            updated_at=timezone.now(),
        )

    @classmethod
    def list_company_offers(cls, company):
        if company is None:
            raise NotFound("Company profile not found.")
        offers = OfferLetter.objects.filter(company=company).select_related(
            "company",
            "candidate__user",
            "job",
            "email_delivery",
        )
        cls._expire_overdue(offers)
        return offers

    @classmethod
    def get_company_offer(cls, company, offer_id, lock=False):
        if company is None:
            raise NotFound("Company profile not found.")
        offers = OfferLetter.objects.filter(
            company=company,
            pk=offer_id,
        ).select_related(
            "company",
            "candidate__user",
            "job",
            "application__hr_interview",
            "email_delivery",
        )
        if lock:
            offers = offers.select_for_update(of=("self",))
        offer = offers.first()
        if offer is None:
            raise NotFound("Offer letter not found.")
        cls._expire_overdue(
            OfferLetter.objects.filter(pk=offer.pk)
        )
        offer.refresh_from_db()
        return offer

    @classmethod
    def create_draft(cls, company, application_id, offer_data):
        if company is None:
            raise NotFound("Company profile not found.")
        try:
            with transaction.atomic():
                application = (
                    JobApplication.objects.select_for_update(of=("self",))
                    .filter(
                        pk=application_id,
                        job__company=company,
                    )
                    .select_related(
                        "job",
                        "job__company",
                        "candidate",
                        "candidate__user",
                        "hr_interview",
                    )
                    .first()
                )
                if application is None:
                    raise NotFound("Application not found.")
                cls._ensure_eligible(application)
                if OfferLetter.objects.filter(application=application).exists():
                    raise ValidationError(
                        "An offer letter already exists for this application."
                    )
                return OfferLetter.objects.create(
                    company=company,
                    candidate=application.candidate,
                    job=application.job,
                    application=application,
                    **offer_data,
                )
        except IntegrityError as error:
            raise ValidationError(
                "An offer letter already exists for this application."
            ) from error

    @classmethod
    def update_draft(cls, company, offer_id, offer_data):
        with transaction.atomic():
            offer = cls.get_company_offer(company, offer_id, lock=True)
            if offer.status != OfferLetter.OfferStatus.DRAFT:
                raise ValidationError("Only draft offers can be updated.")
            delivery = getattr(offer, "email_delivery", None)
            if delivery and delivery.status in (
                OfferEmailDelivery.DeliveryStatus.PREPARING,
                OfferEmailDelivery.DeliveryStatus.SENDING,
                OfferEmailDelivery.DeliveryStatus.UNKNOWN,
                OfferEmailDelivery.DeliveryStatus.DELIVERED,
            ):
                raise ValidationError(
                    "This offer cannot be edited while delivery is in progress "
                    "or requires verification."
                )
            for field, value in offer_data.items():
                setattr(offer, field, value)
            offer.save()
            return offer

    @classmethod
    def generate_pdf(cls, company, offer_id):
        with transaction.atomic():
            offer = cls.get_company_offer(company, offer_id, lock=True)
            if offer.status != OfferLetter.OfferStatus.DRAFT:
                raise ValidationError("PDFs can only be regenerated for draft offers.")
            if not is_offer_pdf_current(offer):
                save_offer_pdf(offer)
            return offer

    @classmethod
    def prepare_preview(
        cls,
        company,
        offer_id,
        request_id=None,
        if_none_match=None,
    ):
        with transaction.atomic():
            offer = cls.get_company_offer(company, offer_id, lock=True)
            current_checksum = None
            if offer.status == OfferLetter.OfferStatus.DRAFT:
                current_checksum = get_offer_pdf_checksum(
                    offer,
                    request_id,
                    "preview_validation",
                )
                if (
                    offer.generated_pdf
                    and offer.generated_pdf_checksum
                    and offer.generated_pdf_checksum == current_checksum
                    and if_none_match == f'"{current_checksum}"'
                ):
                    return offer, None, current_checksum
            elif (
                offer.generated_pdf_checksum
                and if_none_match == f'"{offer.generated_pdf_checksum}"'
            ):
                return offer, None, offer.generated_pdf_checksum

            try:
                pdf_content = get_offer_pdf_bytes(
                    offer,
                    allow_regeneration=(
                        offer.status == OfferLetter.OfferStatus.DRAFT
                    ),
                    request_id=request_id,
                    current_checksum=current_checksum,
                )
            except FileNotFoundError as error:
                raise NotFound("Offer PDF has not been generated.") from error
            return offer, pdf_content, offer.generated_pdf_checksum

    @classmethod
    def send_offer(cls, company, offer_id, request_id=None):
        with transaction.atomic():
            offer = cls.get_company_offer(company, offer_id, lock=True)
            if offer.status != OfferLetter.OfferStatus.DRAFT:
                raise ValidationError("This offer letter has already been sent.")
            cls._ensure_eligible(offer.application)

            serializer = OfferLetterWriteSerializer(
                instance=offer,
                data={},
                partial=True,
            )
            serializer.is_valid(raise_exception=True)

            delivery = (
                OfferEmailDelivery.objects.select_for_update()
                .filter(offer=offer)
                .first()
            )
            if delivery is None:
                delivery = OfferEmailDelivery.objects.create(
                    offer=offer,
                    request_id=request_id or "",
                )
            elif delivery.status in (
                OfferEmailDelivery.DeliveryStatus.PENDING,
                OfferEmailDelivery.DeliveryStatus.PREPARING,
                OfferEmailDelivery.DeliveryStatus.SENDING,
            ):
                return offer, delivery
            elif delivery.status == OfferEmailDelivery.DeliveryStatus.DELIVERED:
                raise ValidationError("This offer letter has already been sent.")
            elif delivery.status == OfferEmailDelivery.DeliveryStatus.UNKNOWN:
                raise ValidationError(
                    "Email delivery needs verification before it can be retried."
                )
            else:
                raise ValidationError(
                    "This delivery failed. Use the retry action to try again."
                )

            cls._dispatch_delivery(delivery.pk)

        logger.info(
            "offer_email_delivery_queued",
            extra={"offer_id": offer.pk, "request_id": request_id},
        )
        return offer, delivery

    @classmethod
    def retry_offer_send(
        cls,
        company,
        offer_id,
        *,
        confirm_ambiguous=False,
        request_id=None,
    ):
        with transaction.atomic():
            offer = cls.get_company_offer(company, offer_id, lock=True)
            if offer.status != OfferLetter.OfferStatus.DRAFT:
                raise ValidationError("Only draft offers can be sent.")
            cls._ensure_eligible(offer.application)
            delivery = (
                OfferEmailDelivery.objects.select_for_update()
                .filter(offer=offer)
                .first()
            )
            if delivery is None:
                raise NotFound("Offer delivery attempt not found.")
            if delivery.status in (
                OfferEmailDelivery.DeliveryStatus.PENDING,
                OfferEmailDelivery.DeliveryStatus.PREPARING,
                OfferEmailDelivery.DeliveryStatus.SENDING,
            ):
                return offer, delivery
            if delivery.status not in (
                OfferEmailDelivery.DeliveryStatus.FAILED,
                OfferEmailDelivery.DeliveryStatus.UNKNOWN,
            ):
                raise ValidationError("This offer has no retryable delivery.")
            if (
                delivery.status == OfferEmailDelivery.DeliveryStatus.UNKNOWN
                and not confirm_ambiguous
            ):
                raise ValidationError(
                    "Delivery is uncertain. Verify whether the email arrived "
                    "before explicitly confirming a retry."
                )

            delivery.status = OfferEmailDelivery.DeliveryStatus.PENDING
            delivery.failure_message = ""
            delivery.request_id = request_id or ""
            delivery.save(
                update_fields=(
                    "status",
                    "failure_message",
                    "request_id",
                    "updated_at",
                )
            )
            cls._dispatch_delivery(delivery.pk)

        logger.info(
            "offer_email_delivery_retry_queued",
            extra={"offer_id": offer.pk, "request_id": request_id},
        )
        return offer, delivery

    @staticmethod
    def _dispatch_delivery(delivery_id):
        def dispatch():
            from company_app.tasks import send_offer_email

            send_offer_email.delay(delivery_id)

        transaction.on_commit(dispatch, robust=True)
