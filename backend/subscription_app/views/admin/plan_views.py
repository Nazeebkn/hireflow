
import logging

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError

from rest_framework import status
from rest_framework.exceptions import (
    APIException,
    ValidationError as DRFValidationError,
)
from rest_framework.response import Response
from rest_framework.views import APIView

from admin_app.permissions import IsAdminUser

from subscription_app.serializers.plan.plan_serializer import PlanSerializer
from subscription_app.services.plan.plan_service import PlanService


logger = logging.getLogger(__name__)


class PlanConflictError(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "The requested plan conflicts with existing data."
    default_code = "plan_conflict"


def handle_plan_error(error):

    if isinstance(error, DjangoValidationError):
        if hasattr(error, "message_dict"):
            detail = error.message_dict
        else:
            detail = error.messages

        raise DRFValidationError(detail) from error

    if isinstance(error, IntegrityError):
        logger.exception("Subscription plan database conflict.")
        raise PlanConflictError() from error

    raise error


class PlanListCreateView(APIView):

    permission_classes = [IsAdminUser]

    def get(self, request):
        plans = PlanService.get_all_plans()

        serializer = PlanSerializer(plans, many=True)

        return Response(
            serializer.data,
            status=status.HTTP_200_OK
        )

    def post(self, request):
        serializer = PlanSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            plan = PlanService.create_plan(
                **serializer.validated_data
            )
        except (DjangoValidationError, IntegrityError) as error:
            handle_plan_error(error)

        response_serializer = PlanSerializer(plan)

        return Response(
            response_serializer.data,
            status=status.HTTP_201_CREATED
        )


class PlanDetailView(APIView):

    permission_classes = [IsAdminUser]

    def get(self, request, plan_id):
        plan = PlanService.get_plan_by_id(plan_id)

        serializer = PlanSerializer(plan)

        return Response(
            serializer.data,
            status=status.HTTP_200_OK
        )

    def put(self, request, plan_id):
        serializer = PlanSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            plan = PlanService.update_plan(
                plan_id,
                **serializer.validated_data
            )
        except (DjangoValidationError, IntegrityError) as error:
            handle_plan_error(error)

        response_serializer = PlanSerializer(plan)

        return Response(
            response_serializer.data,
            status=status.HTTP_200_OK
        )

    def patch(self, request, plan_id):
        serializer = PlanSerializer(
            data=request.data,
            partial=True
        )
        serializer.is_valid(raise_exception=True)

        try:
            plan = PlanService.update_plan(
                plan_id,
                **serializer.validated_data
            )
        except (DjangoValidationError, IntegrityError) as error:
            handle_plan_error(error)

        response_serializer = PlanSerializer(plan)

        return Response(
            response_serializer.data,
            status=status.HTTP_200_OK
        )
