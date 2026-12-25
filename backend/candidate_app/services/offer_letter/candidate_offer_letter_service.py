from django.utils import timezone
from rest_framework.exceptions import NotFound

from company_app.models import OfferLetter


class CandidateOfferLetterService:
    CANDIDATE_VISIBLE_STATUSES = (
        OfferLetter.OfferStatus.SENT,
        OfferLetter.OfferStatus.ACCEPTED,
        OfferLetter.OfferStatus.DECLINED,
        OfferLetter.OfferStatus.EXPIRED,
    )

    @classmethod
    def list_offers(cls, candidate, application_id=None):
        if candidate is None:
            raise NotFound("Candidate profile not found.")
        offers = OfferLetter.objects.filter(
            candidate=candidate,
            status__in=cls.CANDIDATE_VISIBLE_STATUSES,
        ).select_related("company", "job")
        if application_id is not None:
            offers = offers.filter(application_id=application_id)
        offers.filter(
            status=OfferLetter.OfferStatus.SENT,
            offer_expiry_date__lt=timezone.localdate(),
        ).update(
            status=OfferLetter.OfferStatus.EXPIRED,
            updated_at=timezone.now(),
        )
        return offers

    @classmethod
    def get_offer(cls, candidate, offer_id, application_id):
        if candidate is None or application_id is None:
            raise NotFound("Candidate profile not found.")
        offer = (
            OfferLetter.objects.filter(
                candidate=candidate,
                pk=offer_id,
                application_id=application_id,
            )
            .select_related("company", "job", "candidate__user")
            .first()
        )
        if offer is None:
            raise NotFound("Offer letter not found.")
        if (
            offer.status == OfferLetter.OfferStatus.SENT
            and offer.offer_expiry_date < timezone.localdate()
        ):
            offer.status = OfferLetter.OfferStatus.EXPIRED
            offer.updated_at = timezone.now()
            offer.save(update_fields=("status", "updated_at"))
        if offer.status != OfferLetter.OfferStatus.SENT:
            raise NotFound("Offer letter not found.")
        return offer
