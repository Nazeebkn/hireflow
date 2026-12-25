import logging
import time
import uuid

from django.http import FileResponse
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from candidate_app.serializers.offer_letter.candidate_offer_letter_serializer import (
    CandidateOfferLetterSerializer,
)
from candidate_app.services.offer_letter.candidate_offer_letter_service import (
    CandidateOfferLetterService,
)

logger = logging.getLogger(__name__)


def _candidate_offer_request_id(request):
    try:
        return str(uuid.UUID(request.query_params.get("diagnostic_id", "")))
    except (AttributeError, TypeError, ValueError):
        return str(uuid.uuid4())


def _application_id(request, *, required=False):
    raw_application_id = request.query_params.get("application_id")
    if raw_application_id is None and not required:
        return None
    try:
        application_id = int(raw_application_id)
        if application_id <= 0:
            raise ValueError
        return application_id
    except (TypeError, ValueError):
        raise ValidationError({"application_id": "A valid application ID is required."})


class CandidateOfferListAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        request_id = _candidate_offer_request_id(request)
        application_id = _application_id(request)
        started_at = time.perf_counter()
        try:
            candidate = getattr(request.user, "candidate_profile", None)
            offers = CandidateOfferLetterService.list_offers(
                candidate,
                application_id=application_id,
            )
            return Response(
                CandidateOfferLetterSerializer(offers, many=True).data
            )
        finally:
            logger.info(
                "candidate_offer_status_endpoint_complete",
                extra={
                    "application_id": application_id,
                    "request_id": request_id,
                    "duration_ms": round(
                        (time.perf_counter() - started_at) * 1000,
                        2,
                    ),
                },
            )


class CandidateOfferDetailAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, offer_id):
        candidate = getattr(request.user, "candidate_profile", None)
        offer = CandidateOfferLetterService.get_offer(
            candidate,
            offer_id,
            _application_id(request, required=True),
        )
        return Response(CandidateOfferLetterSerializer(offer).data)


class CandidateOfferPDFAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, offer_id):
        candidate = getattr(request.user, "candidate_profile", None)
        offer = CandidateOfferLetterService.get_offer(
            candidate,
            offer_id,
            _application_id(request, required=True),
        )
        if not offer.generated_pdf:
            raise NotFound("Offer PDF is not available.")
        as_attachment = request.query_params.get("download", "").lower() == "true"
        return FileResponse(
            offer.generated_pdf.open("rb"),
            as_attachment=as_attachment,
            filename=f"offer-letter-{offer.pk}.pdf",
            content_type="application/pdf",
        )
