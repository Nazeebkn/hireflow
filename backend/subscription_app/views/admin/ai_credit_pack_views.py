import logging

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError
from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from admin_app.permissions import IsAdminUser
from subscription_app.serializers.ai_credit_pack_serializer import (
    AICreditPackSerializer,
)
from subscription_app.services.ai_credit_pack_service import (
    AICreditPackConflictError,
    AICreditPackInUseError,
    AICreditPackService,
)

logger = logging.getLogger(__name__)


class AICreditPackConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "The AI credit package conflicts with existing data."
    default_code = "ai_credit_pack_conflict"


class AICreditPackInUse(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_code = "ai_credit_pack_in_use"

    def __init__(self, detail):
        super().__init__(detail=detail)


def handle_ai_credit_pack_error(error):
    if isinstance(error, DjangoValidationError):
        detail = (
            error.message_dict
            if hasattr(error, "message_dict")
            else error.messages
        )
        raise DRFValidationError(detail) from error
    if isinstance(error, (IntegrityError, AICreditPackConflictError)):
        logger.exception("AI credit package database conflict.")
        raise AICreditPackConflict() from error
    raise error


class AICreditPackListCreateView(APIView):
    permission_classes = [IsAdminUser]

    def get(self, request):
        serializer = AICreditPackSerializer(
            AICreditPackService.get_all(),
            many=True,
        )
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request):
        serializer = AICreditPackSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            pack = AICreditPackService.create(**serializer.validated_data)
        except (
            DjangoValidationError,
            IntegrityError,
            AICreditPackConflictError,
        ) as error:
            handle_ai_credit_pack_error(error)
        return Response(
            AICreditPackSerializer(pack).data,
            status=status.HTTP_201_CREATED,
        )


class AICreditPackDetailView(APIView):
    permission_classes = [IsAdminUser]

    def get(self, request, pack_id):
        try:
            pack = AICreditPackService.get_by_id(pack_id)
        except DjangoValidationError as error:
            handle_ai_credit_pack_error(error)
        return Response(
            AICreditPackSerializer(pack).data,
            status=status.HTTP_200_OK,
        )

    def put(self, request, pack_id):
        try:
            pack = AICreditPackService.get_by_id(pack_id)
        except DjangoValidationError as error:
            handle_ai_credit_pack_error(error)
        serializer = AICreditPackSerializer(
            instance=pack,
            data=request.data,
        )
        serializer.is_valid(raise_exception=True)
        return self._update(pack_id, serializer)

    def patch(self, request, pack_id):
        try:
            pack = AICreditPackService.get_by_id(pack_id)
        except DjangoValidationError as error:
            handle_ai_credit_pack_error(error)
        serializer = AICreditPackSerializer(
            instance=pack,
            data=request.data,
            partial=True,
        )
        serializer.is_valid(raise_exception=True)
        return self._update(pack_id, serializer)

    def _update(self, pack_id, serializer):
        try:
            pack = AICreditPackService.update(
                pack_id,
                **serializer.validated_data,
            )
        except (
            DjangoValidationError,
            IntegrityError,
            AICreditPackConflictError,
        ) as error:
            handle_ai_credit_pack_error(error)
        return Response(
            AICreditPackSerializer(pack).data,
            status=status.HTTP_200_OK,
        )

    def delete(self, request, pack_id):
        try:
            AICreditPackService.delete(pack_id)
        except DjangoValidationError as error:
            handle_ai_credit_pack_error(error)
        except AICreditPackInUseError as error:
            raise AICreditPackInUse(str(error)) from error
        return Response(status=status.HTTP_204_NO_CONTENT)
