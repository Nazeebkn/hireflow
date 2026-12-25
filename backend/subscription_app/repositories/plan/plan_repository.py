
from django.db import transaction

from subscription_app.models import SubscriptionPlan


class PlanRepository:

    @staticmethod
    def get_all_active_plans():
        return SubscriptionPlan.objects.filter(
            is_active=True
        ).order_by("price", "id")



    @staticmethod
    def get_all_plans():
        return SubscriptionPlan.objects.all().order_by("price", "id")



    @staticmethod
    def get_plan_by_id(plan_id):
        return SubscriptionPlan.objects.filter(
            id=plan_id
        ).first()



    @staticmethod
    def get_plan_by_name_and_interval(name, billing_interval):
        return SubscriptionPlan.objects.filter(
            name=name,
            billing_interval=billing_interval
        ).first()



    @staticmethod
    @transaction.atomic
    def create_plan(**data):
        return SubscriptionPlan.objects.create(**data)



    @staticmethod
    @transaction.atomic
    def update_plan(plan_id, **data):
        plan = SubscriptionPlan.objects.select_for_update().filter(
            id=plan_id
        ).first()

        if plan is None:
            return None

        for field, value in data.items():
            setattr(plan, field, value)

        plan.save(
            update_fields=list(data.keys()) + ["updated_at"]
        )

        return plan



    @staticmethod
    def get_active_plan_by_id(plan_id):
        return SubscriptionPlan.objects.filter(
            id=plan_id,
            is_active=True
        ).first()