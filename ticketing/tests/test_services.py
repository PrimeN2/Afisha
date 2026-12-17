from unittest.mock import patch

from django.test import SimpleTestCase
from psycopg.types.json import Jsonb

from ticketing import services


class ReservationServiceTests(SimpleTestCase):
    def test_reserve_passes_items_as_json_parameters(self):
        items = [{"offer_id": 7, "quantity": 2}]
        with patch.object(services, "run_operation", return_value=12) as operation:
            self.assertEqual(services.reserve(9, items), 12)

        sql, params = operation.call_args.args
        self.assertEqual(sql, "SELECT reserve_order(%s, %s)")
        self.assertEqual(params[0], 9)
        self.assertIsInstance(params[1], Jsonb)
        self.assertEqual(params[1].obj, items)

    def test_reserve_leaves_item_validation_to_database(self):
        items = [{"offer_id": 7, "quantity": 1}, {"offer_id": 7, "quantity": 1}]
        with patch.object(services, "run_operation") as operation:
            services.reserve(9, items)
        self.assertEqual(operation.call_args.args[1][1].obj, items)

    def test_operation_sets_lock_timeout_before_query(self):
        query = "SELECT reserve_order(%s, %s)"
        params = [9, Jsonb([{"offer_id": 7, "quantity": 2}])]
        with patch.object(services.connection, "cursor") as cursor_factory:
            cursor = cursor_factory.return_value.__enter__.return_value
            cursor.fetchone.return_value = (12,)
            self.assertEqual(services.run_operation.__wrapped__(query, params), 12)
        self.assertEqual(
            [call.args for call in cursor.execute.call_args_list],
            [("SET LOCAL lock_timeout = '3s'",), (query, params)],
        )
        cursor.fetchone.assert_called_once_with()

    def test_operation_propagates_a_database_failure(self):
        with patch.object(services.connection, "cursor") as factory:
            cursor = factory.return_value.__enter__.return_value
            cursor.execute.side_effect = [None, RuntimeError("database operation failed")]
            with self.assertRaisesMessage(RuntimeError, "database operation failed"):
                services.run_operation.__wrapped__("SELECT reserve_order(%s, %s)", [9, Jsonb([])])
            cursor.fetchone.assert_not_called()


class PaymentResultTests(SimpleTestCase):
    def test_success_reads_issued_tickets(self):
        self.check_result(True)

    def test_decline_returns_empty_queryset(self):
        self.check_result(False)

    def check_result(self, successful):
        outcome = "success" if successful else "decline"
        with (
            patch.object(services, "pay", return_value=17) as pay,
            patch.object(services.Payment.objects, "get") as get,
            patch.object(services, "tickets_with_details") as query,
        ):
            get.return_value.is_successful = successful
            tickets = query.return_value.filter.return_value
            result = services.payment_result(2, 3, "payment-key", outcome)
        pay.assert_called_once_with(2, 3, "payment-key", outcome)
        get.assert_called_once_with(pk=17)
        query.return_value.filter.assert_called_once_with(order_item__order_id=3)
        self.assertIs(result["payment"], get.return_value)
        self.assertIs(result["tickets"], tickets if successful else tickets.none.return_value)
        self.assertEqual(tickets.none.call_count, 0 if successful else 1)
