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
