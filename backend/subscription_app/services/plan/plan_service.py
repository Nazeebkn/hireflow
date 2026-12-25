
from django.core.exceptions import ValidationError

from subscription_app.repositories.plan.plan_repository import PlanRepository


class PlanService:

    @staticmethod
    def get_all_plans():
        return PlanRepository.get_all_plans()

    @staticmethod
    def get_all_active_plans():
        return PlanRepository.get_all_active_plans()

    @staticmethod
    def get_plan_by_id(plan_id):
        plan = PlanRepository.get_plan_by_id(plan_id)

        if plan is None:
            raise ValidationError("Subscription plan not found.")

        return plan

    @staticmethod
    def create_plan(**data):
        existing_plan = PlanRepository.get_plan_by_name_and_interval(
            name=data["name"],
            billing_interval=data["billing_interval"]
        )

        if existing_plan is not None:
            raise ValidationError(
                "A plan with this name and billing interval already exists."
            )

        return PlanRepository.create_plan(**data)

    @staticmethod
    def update_plan(plan_id, **data):
        plan = PlanService.get_plan_by_id(plan_id)

        name = data.get("name", plan.name)
        billing_interval = data.get(
            "billing_interval",
            plan.billing_interval
        )

        existing_plan = PlanRepository.get_plan_by_name_and_interval(
            name=name,
            billing_interval=billing_interval
        )

        if existing_plan is not None and existing_plan.id != plan.id:
            raise ValidationError(
                "A plan with this name and billing interval already exists."
            )

        updated_plan = PlanRepository.update_plan(
            plan_id=plan_id,
            **data
        )

        if updated_plan is None:
            raise ValidationError("Subscription plan not found.")

        return updated_plan



    @staticmethod
    def get_active_plan_by_id(plan_id):
        plan = PlanRepository.get_active_plan_by_id(plan_id)

        if plan is None:
            raise ValidationError("Subscription plan not found.")

        return plan
