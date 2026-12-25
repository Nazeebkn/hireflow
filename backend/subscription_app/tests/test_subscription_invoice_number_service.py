from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier
from unittest.mock import patch

from django.db import (
    IntegrityError,
    close_old_connections,
    connection,
    transaction,
)
from django.test import TransactionTestCase

from subscription_app.models import SubscriptionInvoiceNumberCounter
from subscription_app.repositories.payment.subscription_invoice_number_repository import (
    SubscriptionInvoiceNumberRepository,
)
from subscription_app.services.payment.subscription_invoice_number_service import (
    InvoiceNumberSequenceExhausted,
    SubscriptionInvoiceNumberService,
)


class SubscriptionInvoiceNumberServiceTests(TransactionTestCase):
    reset_sequences = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.counter_table_created = (
            SubscriptionInvoiceNumberCounter._meta.db_table
            not in connection.introspection.table_names()
        )
        if cls.counter_table_created:
            with connection.schema_editor() as schema_editor:
                schema_editor.create_model(SubscriptionInvoiceNumberCounter)

    @classmethod
    def tearDownClass(cls):
        if cls.counter_table_created:
            with connection.schema_editor() as schema_editor:
                schema_editor.delete_model(SubscriptionInvoiceNumberCounter)
        super().tearDownClass()

    def test_first_invoice_number_for_year(self):
        with patch(
            "subscription_app.services.payment.subscription_invoice_number_service.timezone.localdate",
            return_value=date(2026, 12, 2),
        ):
            invoice_number = (
                SubscriptionInvoiceNumberService
                .allocate_next_invoice_number()
            )

        self.assertEqual(invoice_number, "HF-INV-2026-000001")

    def test_invoice_numbers_increment_sequentially(self):
        with patch(
            "subscription_app.services.payment.subscription_invoice_number_service.timezone.localdate",
            return_value=date(2026, 12, 2),
        ):
            first_number = (
                SubscriptionInvoiceNumberService
                .allocate_next_invoice_number()
            )
            second_number = (
                SubscriptionInvoiceNumberService
                .allocate_next_invoice_number()
            )

        self.assertEqual(first_number, "HF-INV-2026-000001")
        self.assertEqual(second_number, "HF-INV-2026-000002")

    def test_new_year_starts_a_separate_sequence(self):
        with patch(
            "subscription_app.services.payment.subscription_invoice_number_service.timezone.localdate",
            return_value=date(2026, 12, 31),
        ):
            first_year_number = (
                SubscriptionInvoiceNumberService
                .allocate_next_invoice_number()
            )

        with patch(
            "subscription_app.services.payment.subscription_invoice_number_service.timezone.localdate",
            return_value=date(2027, 1, 1),
        ):
            new_year_number = (
                SubscriptionInvoiceNumberService
                .allocate_next_invoice_number()
            )

        self.assertEqual(first_year_number, "HF-INV-2026-000001")
        self.assertEqual(new_year_number, "HF-INV-2027-000001")

    def test_exhaustion_raises_without_incrementing_counter(self):
        year = 2026
        SubscriptionInvoiceNumberCounter.objects.create(
            year=year,
            last_issued_number=999999,
        )

        with patch(
            "subscription_app.services.payment.subscription_invoice_number_service.timezone.localdate",
            return_value=date(year, 12, 31),
        ):
            with self.assertRaises(InvoiceNumberSequenceExhausted):
                SubscriptionInvoiceNumberService.allocate_next_invoice_number()

        counter = SubscriptionInvoiceNumberCounter.objects.get(year=year)
        self.assertEqual(counter.last_issued_number, 999999)

    def test_rolled_back_outer_transaction_does_not_consume_number(self):
        with patch(
            "subscription_app.services.payment.subscription_invoice_number_service.timezone.localdate",
            return_value=date(2026, 12, 2),
        ):
            with self.assertRaises(RuntimeError):
                with transaction.atomic():
                    SubscriptionInvoiceNumberService.allocate_next_invoice_number()
                    raise RuntimeError("Roll back allocation.")

            next_number = (
                SubscriptionInvoiceNumberService
                .allocate_next_invoice_number()
            )

        self.assertEqual(next_number, "HF-INV-2026-000001")

    def test_counter_creation_race_reuses_concurrently_created_counter(self):
        counter = SubscriptionInvoiceNumberCounter(
            year=2026,
            last_issued_number=0,
        )
        manager = SubscriptionInvoiceNumberCounter.objects

        with patch.object(
            manager,
            "get",
            side_effect=[
                SubscriptionInvoiceNumberCounter.DoesNotExist,
                counter,
            ],
        ) as get_counter:
            with patch.object(
                manager,
                "create",
                side_effect=IntegrityError("Concurrent counter creation."),
            ) as create_counter:
                result = (
                    SubscriptionInvoiceNumberRepository
                    .get_or_create_year_counter(2026)
                )

        self.assertIs(result, counter)
        create_counter.assert_called_once_with(
            year=2026,
            last_issued_number=0,
        )
        self.assertEqual(get_counter.call_count, 2)

    def test_concurrent_first_allocations_are_unique_and_sequential(self):
        if not connection.features.has_select_for_update:
            self.skipTest("Concurrent allocation requires row-level locking.")

        barrier = Barrier(2)

        def allocate_number():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return (
                    SubscriptionInvoiceNumberService
                    .allocate_next_invoice_number()
                )
            finally:
                close_old_connections()

        with patch(
            "subscription_app.services.payment.subscription_invoice_number_service.timezone.localdate",
            return_value=date(2026, 12, 2),
        ):
            with ThreadPoolExecutor(max_workers=2) as executor:
                invoice_numbers = list(
                    executor.map(lambda _: allocate_number(), range(2))
                )

        self.assertCountEqual(
            invoice_numbers,
            ["HF-INV-2026-000001", "HF-INV-2026-000002"],
        )
        counter = SubscriptionInvoiceNumberCounter.objects.get(year=2026)
        self.assertEqual(counter.last_issued_number, 2)
