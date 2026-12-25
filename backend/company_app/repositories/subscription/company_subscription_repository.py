from django.db import transaction

from subscription_app.models import Subscription


class CompanySubscriptionRepository:

    @staticmethod
    def get_subscription_for_company(subscription_id, user_id):
        return Subscription.objects.filter(
            id=subscription_id,
            company__user_id=user_id,
        ).first()

    @staticmethod
    def get_subscription_for_company_for_update(subscription_id, user_id):
        return (
            Subscription.objects
            .select_for_update()
            .filter(
                id=subscription_id,
                company__user_id=user_id,
            )
            .first()
        )

    @staticmethod
    @transaction.atomic
    def save_subscription(subscription, update_fields):
        subscription.save(update_fields=update_fields)
        return subscription
