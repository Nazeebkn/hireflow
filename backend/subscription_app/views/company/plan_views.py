from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

from subscription_app.permissions import IsCompanyUser
from subscription_app.serializers.plan.plan_serializer import PlanSerializer
from subscription_app.services.plan.plan_service import PlanService


class CompanyPlanListView(APIView):

    permission_classes = [IsCompanyUser]

    def get(self, request):
        plans = PlanService.get_all_active_plans()

        serializer = PlanSerializer(plans, many=True)

        return Response(
            serializer.data,
            status=status.HTTP_200_OK
        )


class CompanyPlanDetailView(APIView):

    permission_classes = [IsCompanyUser]

    def get(self, request, plan_id):
        plan = PlanService.get_active_plan_by_id(plan_id)

        serializer = PlanSerializer(plan)

        return Response(
            serializer.data,
            status=status.HTTP_200_OK
        )