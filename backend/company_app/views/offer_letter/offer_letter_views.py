import logging
import time
import uuid

from django.core.files.base import ContentFile
from django.http import FileResponse, HttpResponseNotModified
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from company_app.serializers.offer_letter.offer_letter_serializer import (
    CompanyOfferLetterSerializer,
    OfferLetterWriteSerializer,
)
from company_app.services.offer_letter.offer_letter_service import (
    OfferLetterService,
)

logger = logging.getLogger(__name__)


def _offer_request_id(request):
    try:
        return str(uuid.UUID(request.query_params.get("diagnostic_id", "")))
    except (AttributeError, TypeError, ValueError):
        return str(uuid.uuid4())


class OfferRetrySerializer(serializers.Serializer):
    confirm_ambiguous = serializers.BooleanField(default=False)


class CompanyOfferCreateAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, application_id):
        serializer = OfferLetterWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        company = getattr(request.user, "company_profile", None)
        offer = OfferLetterService.create_draft(
            company=company,
            application_id=application_id,
            offer_data=serializer.validated_data,
        )
        return Response(
            CompanyOfferLetterSerializer(offer).data,
            status=status.HTTP_201_CREATED,
        )


class CompanyOfferListAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        company = getattr(request.user, "company_profile", None)
        offers = OfferLetterService.list_company_offers(company)
        return Response(CompanyOfferLetterSerializer(offers, many=True).data)


class CompanyOfferDetailAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, offer_id):
        company = getattr(request.user, "company_profile", None)
        offer = OfferLetterService.get_company_offer(company, offer_id)
        return Response(CompanyOfferLetterSerializer(offer).data)

    def patch(self, request, offer_id):
        company = getattr(request.user, "company_profile", None)
        offer = OfferLetterService.get_company_offer(company, offer_id)
        serializer = OfferLetterWriteSerializer(
            instance=offer,
            data=request.data,
            partial=True,
        )
        serializer.is_valid(raise_exception=True)
        offer = OfferLetterService.update_draft(
            company=company,
            offer_id=offer_id,
            offer_data=serializer.validated_data,
        )
        return Response(CompanyOfferLetterSerializer(offer).data)


class CompanyOfferPDFAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, offer_id):
        company = getattr(request.user, "company_profile", None)
        offer = OfferLetterService.generate_pdf(company, offer_id)
        return Response(CompanyOfferLetterSerializer(offer).data)


class CompanyOfferPreviewAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, offer_id):
        request_id = _offer_request_id(request)
        started_at = time.perf_counter()
        try:
            company = getattr(request.user, "company_profile", None)
            offer, pdf_content, checksum = OfferLetterService.prepare_preview(
                company,
                offer_id,
                request_id=request_id,
                if_none_match=request.headers.get("If-None-Match"),
            )
            response = (
                HttpResponseNotModified()
                if pdf_content is None
                else FileResponse(
                    ContentFile(pdf_content),
                    as_attachment=False,
                    filename=f"offer-letter-{offer.pk}.pdf",
                    content_type="application/pdf",
                )
            )
            if checksum:
                response["ETag"] = f'"{checksum}"'
            return response
        finally:
            logger.info(
                "offer_preview_endpoint_complete",
                extra={
                    "offer_id": offer_id,
                    "request_id": request_id,
                    "duration_ms": round(
                        (time.perf_counter() - started_at) * 1000,
                        2,
                    ),
                },
            )


class CompanyOfferSendAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, offer_id):
        request_id = _offer_request_id(request)
        started_at = time.perf_counter()
        try:
            company = getattr(request.user, "company_profile", None)
            offer, delivery = OfferLetterService.send_offer(
                company,
                offer_id,
                request_id=request_id,
            )
            offer = OfferLetterService.get_company_offer(company, offer_id)
            delivery = offer.email_delivery
            return Response(
                {
                    "message": "Offer email queued for delivery.",
                    "offer": CompanyOfferLetterSerializer(offer).data,
                    "delivery_status": delivery.status,
                },
                status=status.HTTP_202_ACCEPTED,
            )
        finally:
            logger.info(
                "offer_send_endpoint_complete",
                extra={
                    "offer_id": offer_id,
                    "request_id": request_id,
                    "duration_ms": round(
                        (time.perf_counter() - started_at) * 1000,
                        2,
                    ),
                },
            )


class CompanyOfferRetrySendAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, offer_id):
        request_id = _offer_request_id(request)
        started_at = time.perf_counter()
        serializer = OfferRetrySerializer(data=request.data or {})
        try:
            serializer.is_valid(raise_exception=True)
            company = getattr(request.user, "company_profile", None)
            offer, delivery = OfferLetterService.retry_offer_send(
                company,
                offer_id,
                confirm_ambiguous=serializer.validated_data[
                    "confirm_ambiguous"
                ],
                request_id=request_id,
            )
            offer = OfferLetterService.get_company_offer(company, offer_id)
            delivery = offer.email_delivery
            return Response(
                {
                    "message": "Offer email retry queued for delivery.",
                    "offer": CompanyOfferLetterSerializer(offer).data,
                    "delivery_status": delivery.status,
                },
                status=status.HTTP_202_ACCEPTED,
            )
        finally:
            logger.info(
                "offer_send_retry_endpoint_complete",
                extra={
                    "offer_id": offer_id,
                    "request_id": request_id,
                    "duration_ms": round(
                        (time.perf_counter() - started_at) * 1000,
                        2,
                    ),
                },
            )
