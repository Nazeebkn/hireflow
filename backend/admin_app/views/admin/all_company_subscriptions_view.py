from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from admin_app.permissions import IsAdminUser
from company_app.serializers.subscription.company_subscription_cancellation_serializer import (
    CompanySubscriptionCancellationSerializer,
)
from admin_app.serializers.admin.all_company_subscriptions_serializer import (
    AdminAllCompanySubscriptionsPaginationSerializer,
    AdminAllCompanySubscriptionsResponseSerializer,
    AdminSubscriptionStatusActionSerializer,
)
from admin_app.services.admin.all_company_subscriptions_service import (
    AdminAllCompanySubscriptionsService,
)


class AdminAllCompanySubscriptionsAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request):
        pagination_serializer = (
            AdminAllCompanySubscriptionsPaginationSerializer(
                data=request.query_params,
            )
        )
        pagination_serializer.is_valid(raise_exception=True)
        subscriptions = AdminAllCompanySubscriptionsService.get_subscriptions(
            **pagination_serializer.validated_data,
        )
        output_serializer = AdminAllCompanySubscriptionsResponseSerializer(
            subscriptions,
        )
        return Response(output_serializer.data, status=status.HTTP_200_OK)


class AdminSubscriptionStatusAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def patch(self, request, subscription_id):
        action_serializer = AdminSubscriptionStatusActionSerializer(
            data=request.data,
        )
        action_serializer.is_valid(raise_exception=True)
        subscription = (
            AdminAllCompanySubscriptionsService.schedule_cancellation(
                subscription_id=subscription_id,
            )
        )
        output_serializer = CompanySubscriptionCancellationSerializer(
            subscription,
        )
        return Response(output_serializer.data, status=status.HTTP_200_OK)
