from django.db import IntegrityError, transaction

from subscription_app.models import SubscriptionInvoiceNumberCounter


class SubscriptionInvoiceNumberRepository:
    MAX_COUNTER_CREATION_ATTEMPTS = 3

    @staticmethod
    def get_or_create_year_counter(year):
        for attempt in range(
            SubscriptionInvoiceNumberRepository.MAX_COUNTER_CREATION_ATTEMPTS
        ):
            try:
                return SubscriptionInvoiceNumberCounter.objects.get(year=year)
            except SubscriptionInvoiceNumberCounter.DoesNotExist:
                pass

            try:
                with transaction.atomic():
                    return SubscriptionInvoiceNumberCounter.objects.create(
                        year=year,
                        last_issued_number=0,
                    )
            except IntegrityError as error:
                try:
                    return SubscriptionInvoiceNumberCounter.objects.get(
                        year=year
                    )
                except SubscriptionInvoiceNumberCounter.DoesNotExist:
                    if (
                        attempt + 1
                        == SubscriptionInvoiceNumberRepository
                        .MAX_COUNTER_CREATION_ATTEMPTS
                    ):
                        raise error

    @staticmethod
    def get_year_counter_for_update(year):
        return (
            SubscriptionInvoiceNumberCounter.objects
            .select_for_update()
            .get(year=year)
        )

    @staticmethod
    def save_counter(counter):
        counter.save(update_fields=["last_issued_number"])
        return counter
