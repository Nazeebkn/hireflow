from django.db import transaction
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from admin_app.services.notification.subscription_notification_service import (
    AdminSubscriptionNotificationService,
)
from company_app.serializers.subscription.company_subscription_cancellation_serializer import (
    CompanySubscriptionCancellationSerializer,
)
from company_app.services.subscription.company_subscription_cancellation_service import (
    CompanySubscriptionCancellationService,
)


class CompanySubscriptionCancellationAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, subscription_id):
        subscription = (
            CompanySubscriptionCancellationService.get_cancellation_status(
                user=request.user,
                subscription_id=subscription_id,
            )
        )
        serializer = CompanySubscriptionCancellationSerializer(subscription)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request, subscription_id):
        with transaction.atomic():
            subscription = (
                CompanySubscriptionCancellationService.request_cancellation(
                    user=request.user,
                    subscription_id=subscription_id,
                )
            )
            AdminSubscriptionNotificationService.cancellation_scheduled(
                subscription
            )
        serializer = CompanySubscriptionCancellationSerializer(subscription)
        return Response(serializer.data, status=status.HTTP_200_OK)


class CompanySubscriptionReactivationAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, subscription_id):
        subscription = (
            CompanySubscriptionCancellationService.reactivate_subscription(
                user=request.user,
                subscription_id=subscription_id,
            )
        )
        serializer = CompanySubscriptionCancellationSerializer(
            subscription,
            context={"reactivated": True},
        )
        return Response(serializer.data, status=status.HTTP_200_OK)
