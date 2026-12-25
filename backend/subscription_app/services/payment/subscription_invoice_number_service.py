from django.db import transaction
from django.utils import timezone

from subscription_app.repositories.payment.subscription_invoice_number_repository import (
    SubscriptionInvoiceNumberRepository,
)


class InvoiceNumberSequenceExhausted(RuntimeError):
    def __init__(self, year):
        super().__init__(
            f"The invoice number sequence for {year} is exhausted."
        )


class SubscriptionInvoiceNumberService:
    MAX_SEQUENCE_NUMBER = 999999

    @staticmethod
    @transaction.atomic
    def allocate_next_invoice_number():
        issue_year = timezone.localdate().year
        SubscriptionInvoiceNumberRepository.get_or_create_year_counter(
            issue_year
        )
        counter = (
            SubscriptionInvoiceNumberRepository
            .get_year_counter_for_update(issue_year)
        )

        if (
            counter.last_issued_number
            >= SubscriptionInvoiceNumberService.MAX_SEQUENCE_NUMBER
        ):
            raise InvoiceNumberSequenceExhausted(issue_year)

        next_number = counter.last_issued_number + 1
        counter.last_issued_number = next_number
        SubscriptionInvoiceNumberRepository.save_counter(counter)

        return f"HF-INV-{issue_year}-{next_number:06d}"
