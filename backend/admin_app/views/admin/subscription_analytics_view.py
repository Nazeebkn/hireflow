from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from admin_app.permissions import IsAdminUser
from admin_app.serializers.admin.subscription_analytics_serializer import (
    AdminSubscriptionAnalyticsFiltersSerializer,
    AdminSubscriptionAnalyticsResponseSerializer,
)
from admin_app.services.admin.subscription_analytics_service import (
    AdminSubscriptionAnalyticsService,
)


class AdminSubscriptionAnalyticsAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request):
        filters_serializer = AdminSubscriptionAnalyticsFiltersSerializer(
            data=request.query_params,
        )
        filters_serializer.is_valid(raise_exception=True)
        analytics = AdminSubscriptionAnalyticsService.get_analytics(
            **filters_serializer.validated_data,
        )
        response_serializer = AdminSubscriptionAnalyticsResponseSerializer(
            analytics,
        )
        return Response(response_serializer.data, status=status.HTTP_200_OK)
