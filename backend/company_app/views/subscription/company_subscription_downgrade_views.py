from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import status
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from company_app.serializers.payment.company_subscription_payment_serializer import (
    CompanySubscriptionOrderSerializer,
)
from company_app.serializers.subscription.company_subscription_downgrade_serializer import (
    CompanySubscriptionDowngradeRequestSerializer,
    CompanySubscriptionDowngradeSerializer,
)
from company_app.services.payment.company_subscription_payment_service import (
    CompanySubscriptionPaymentService,
)
from subscription_app.repositories.subscription.subscription_downgrade_repository import (
    SubscriptionDowngradeRepository,
)
from subscription_app.serializers.subscription.subscription_serializer import (
    SubscriptionSerializer,
)
from subscription_app.services.subscription.subscription_downgrade_service import (
    SubscriptionDowngradeService,
)


class CompanySubscriptionDowngradeAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, subscription_id):
        subscription, downgrade = (
            SubscriptionDowngradeService.get_downgrade_status(
                user=request.user,
                subscription_id=subscription_id,
            )
        )
        return Response(
            {
                "subscription": SubscriptionSerializer(subscription).data,
                "downgrade": (
                    CompanySubscriptionDowngradeSerializer(downgrade).data
                    if downgrade is not None
                    else None
                ),
            },
            status=status.HTTP_200_OK,
        )

    def post(self, request, subscription_id):
        input_serializer = CompanySubscriptionDowngradeRequestSerializer(
            data=request.data
        )
        input_serializer.is_valid(raise_exception=True)
        try:
            order_data, created = (
                CompanySubscriptionPaymentService.create_downgrade_order(
                    user=request.user,
                    subscription_id=subscription_id,
                    plan_id=input_serializer.validated_data["plan_id"],
                )
            )
        except DjangoValidationError as error:
            detail = (
                error.message_dict
                if hasattr(error, "message_dict")
                else error.messages
            )
            raise DRFValidationError(detail) from error

        downgrade = SubscriptionDowngradeRepository.get_for_payment(
            order_data["payment_id"]
        )
        if downgrade is None:
            raise DRFValidationError(
                "The downgrade payment was created but its quote is "
                "unavailable. Check payment status before retrying."
            )
        return Response(
            {
                "downgrade": CompanySubscriptionDowngradeSerializer(
                    downgrade
                ).data,
                "idempotent": not created,
                "order": CompanySubscriptionOrderSerializer(
                    order_data
                ).data,
            },
            status=(
                status.HTTP_201_CREATED
                if created
                else status.HTTP_200_OK
            ),
        )


class CompanySubscriptionDowngradeCancellationAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, subscription_id):
        downgrade, cancelled = (
            SubscriptionDowngradeService.cancel_downgrade(
                user=request.user,
                subscription_id=subscription_id,
            )
        )
        return Response(
            {
                "downgrade": CompanySubscriptionDowngradeSerializer(
                    downgrade
                ).data,
                "idempotent": not cancelled,
            },
            status=status.HTTP_200_OK,
        )
