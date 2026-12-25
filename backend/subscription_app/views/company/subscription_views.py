
import logging

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import status
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from subscription_app.permissions import IsCompanyUser
from subscription_app.serializers.subscription.subscription_serializer import (
    CreateSubscriptionSerializer,
    SubscriptionSerializer,
)
from subscription_app.services.subscription.subscription_service import (
    SubscriptionService,
)

logger = logging.getLogger(__name__)


def handle_subscription_validation_error(error):

    if hasattr(error, "message_dict"):
        detail = error.message_dict
    else:
        detail = error.messages

    raise DRFValidationError(detail) from error


class CompanySubscriptionListCreateView(APIView):
    permission_classes = [IsCompanyUser]

    def get(self, request):
        try:
            subscriptions = SubscriptionService.get_company_subscriptions(
                user=request.user
            )
        except DjangoValidationError as error:
            handle_subscription_validation_error(error)

        serializer = SubscriptionSerializer(
            subscriptions,
            many=True,
        )

        return Response(
            serializer.data,
            status=status.HTTP_200_OK,
        )

    def post(self, request):
        input_serializer = CreateSubscriptionSerializer(
            data=request.data
        )
        input_serializer.is_valid(raise_exception=True)

        try:
            subscription = SubscriptionService.create_subscription(
                user=request.user,
                plan_id=input_serializer.validated_data["plan_id"],
            )
        except DjangoValidationError as error:
            handle_subscription_validation_error(error)

        output_serializer = SubscriptionSerializer(subscription)

        return Response(
            output_serializer.data,
            status=status.HTTP_201_CREATED,
        )


class CompanySubscriptionDetailView(APIView):
    permission_classes = [IsCompanyUser]

    def get(self, request, subscription_id):
        try:
            subscription = SubscriptionService.get_company_subscription(
                user=request.user,
                subscription_id=subscription_id,
            )
        except DjangoValidationError as error:
            handle_subscription_validation_error(error)

        serializer = SubscriptionSerializer(subscription)

        return Response(
            serializer.data,
            status=status.HTTP_200_OK,
        )


class CompanyActiveSubscriptionView(APIView):
    permission_classes = [IsCompanyUser]

    def get(self, request):
        try:
            subscription = SubscriptionService.get_active_subscription(
                user=request.user
            )
        except DjangoValidationError as error:
            handle_subscription_validation_error(error)

        if subscription is None:
            return Response(
                {"detail": "No active subscription found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = SubscriptionSerializer(subscription)

        return Response(
            serializer.data,
            status=status.HTTP_200_OK,
        )
