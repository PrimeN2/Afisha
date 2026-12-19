from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from queue import Queue
from time import monotonic, sleep

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import DatabaseError, connection, connections, transaction
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from ticketing import services
from ticketing.tests import factories
from ticketing.models import AuditLog, Customer, Offer, Order, OrderItem, Payment, Ticket, TicketCategory


class CheckoutTests(TransactionTestCase):
    def setUp(self):
        self.buyer = factories.buyer("buyer", first_name="Иван", last_name="Петров")
        self.other = Customer.objects.create(
            email="other@example.test", first_name="Анна", last_name="Петрова",
        )
        self.venue = factories.venue(city="Казань")
        self.event = factories.event(self.venue, "Концерт")
        self.offer = factories.offer(self.event, "Партер", capacity=2, price=1500)
        self.category = self.offer.category
        self.client = factories.authenticated_client(self.buyer.user)

    def test_order_helpers_follow_the_hold_deadline(self):
        response = self.reserve_api()
        order = Order.objects.get(pk=response.data["id"])
        before = order.expires_at - timedelta(seconds=1)
        deadline = order.expires_at
        self.assertFalse(order.is_expired(before))
        self.assertTrue(order.can_be_paid(before))
        self.assertTrue(order.can_be_cancelled(before))
        self.assertTrue(order.is_expired(deadline))
        self.assertFalse(order.can_be_paid(deadline))
        self.assertFalse(order.can_be_cancelled(deadline))
        self.assertEqual(order.total_tickets, 2)
        order.status = "paid"
        self.assertFalse(order.is_expired(deadline))
        self.assertFalse(order.can_be_paid(before))
        self.assertFalse(order.can_be_cancelled(before))
        order.status = "expired"
        self.assertTrue(order.is_expired(before))

    def test_payment_helper_distinguishes_declined_payment(self):
        response = self.reserve_api()
        order_id = response.data["id"]
        self.assertEqual(self.pay_api(order_id, "decline", "declined").status_code, 200)
        self.assertFalse(Payment.objects.get(order_id=order_id).is_successful)
        self.assertEqual(self.pay_api(order_id, "success", "paid").status_code, 200)
        self.assertTrue(Payment.objects.get(order_id=order_id, outcome="success").is_successful)

    def test_payment_requires_an_unmodified_idempotency_key(self):
        booked = self.reserve_api()
        path = f"/api/orders/{booked.data['id']}/pay/"
        for key in (None, " leading", "trailing ", "bad/key"):
            kwargs = {} if key is None else {"HTTP_IDEMPOTENCY_KEY": key}
            response = self.client.post(path, {"outcome": "success"}, format="json", **kwargs)
            self.assertEqual(response.status_code, 400, response.data)
            self.assertIn("idempotency_key", response.data)
        self.assertFalse(Payment.objects.filter(order_id=booked.data["id"]).exists())

    def reserve_api(self, quantity=2):
        return self.client.post(
            "/api/orders/", {"items": [{"offer_id": self.offer.pk, "quantity": quantity}]},
            format="json",
        )

    def pay_api(self, order_id, outcome, key):
        return self.client.post(
            f"/api/orders/{order_id}/pay/", {"outcome": outcome}, format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    def availability(self):
        with connection.cursor() as cursor:
            cursor.execute("SELECT available_tickets(%s)", [self.offer.pk])
            return cursor.fetchone()[0]

    def test_decline_success_and_replay_preserve_one_sale(self):
        booked = self.reserve_api()
        self.assertEqual(booked.status_code, 201, booked.data)
        self.assertEqual(booked.data["total"], "3000.00")
        order_id = booked.data["id"]
        self.assertEqual(self.availability(), 0)
        self.offer.price = 1800
        self.offer.save(update_fields=["price"])

        rejected = self.pay_api(order_id, "decline", "declined")
        self.assertEqual(rejected.status_code, 200, rejected.data)
        self.assertEqual(rejected.data["payment"]["outcome"], "decline")
        self.assertEqual(rejected.data["tickets"], [])
        self.assertEqual(Order.objects.get(pk=order_id).status, "pending")
        self.assertEqual(self.availability(), 0)

        paid = self.pay_api(order_id, "success", "approved")
        self.assertEqual(paid.status_code, 200, paid.data)
        self.assertEqual(paid.data["payment"]["amount"], "3000.00")
        self.assertEqual(len(paid.data["tickets"]), 2)
        self.assertEqual(self.pay_api(order_id, "success", "approved").data, paid.data)
        self.assertEqual(self.pay_api(order_id, "success", "another").status_code, 409)
        conflict = self.pay_api(order_id, "decline", "approved")
        self.assertEqual((conflict.status_code, conflict.data["code"]), (409, "idempotency_conflict"))
        self.assertEqual(self.pay_api(order_id, "decline", "declined").data, rejected.data)
        self.assertEqual(Payment.objects.filter(outcome="success").count(), 1)
        self.assertEqual(Ticket.objects.count(), 2)
        self.assertEqual(Order.objects.get(pk=order_id).status, "paid")
        self.assertTrue(AuditLog.objects.filter(entity="orders", operation="UPDATE",
                                                old_data__status="pending", new_data__status="paid").exists())
        self.assertTrue(AuditLog.objects.filter(entity="event_ticket_types", operation="UPDATE").exists())

    def test_cancel_releases_quota_and_other_buyer_cannot_access_order(self):
        order_id = self.reserve_api().data["id"]
        passwordless = get_user_model().objects.create_user("another_buyer")
        self.other.user = passwordless
        self.other.save(update_fields=["user"])
        stranger = APIClient()
        stranger.force_authenticate(user=passwordless)
        self.assertEqual(stranger.get(f"/api/orders/{order_id}/").status_code, 404)
        self.assertEqual(stranger.post(f"/api/orders/{order_id}/pay/", {"outcome": "success"},
                                       format="json", HTTP_IDEMPOTENCY_KEY="no-access").status_code, 404)
        cancelled = self.client.post(f"/api/orders/{order_id}/cancel/")
        self.assertEqual((cancelled.status_code, cancelled.data["status"]), (200, "cancelled"))
        self.assertEqual(self.availability(), 2)
        self.assertEqual(self.pay_api(order_id, "success", "after-cancel").status_code, 409)

    def test_expired_orders_stop_holding_quota_before_cleanup(self):
        at = timezone.now() - timedelta(hours=1)
        with transaction.atomic():
            order = Order.objects.create(
                reference="expired-fixture", customer=self.buyer, status="pending", created_at=at,
                expires_at=at + timedelta(minutes=15),
            )
            OrderItem.objects.create(order=order, offer=self.offer, quantity=2, unit_price=1500)
        self.assertEqual(self.availability(), 2)
        buyer_status = self.client.get(f"/api/orders/{order.pk}/").data["status"]
        staff = APIClient()
        staff.force_authenticate(get_user_model().objects.create_user("report-staff", is_staff=True))
        report = staff.get("/api/reports/orders/", {"customer_id": self.buyer.pk})
        self.assertEqual(report.status_code, 200, report.data)
        self.assertEqual(
            (buyer_status, report.data["results"][0]["status"], Order.objects.get(pk=order.pk).status),
            ("expired", "expired", "pending"),
        )
        self.assertEqual(self.pay_api(order.pk, "success", "after-expiry").status_code, 409)
        call_command("expire_holds")
        order.refresh_from_db()
        self.assertEqual(order.status, "expired")

    def test_second_item_failure_undoes_order_items_and_audit(self):
        other_offer = Offer.objects.create(
            event=self.event, category=TicketCategory.objects.create(name="VIP"), price=3000, capacity=1,
        )
        response = self.client.post("/api/orders/", {"items": [
            {"offer_id": self.offer.pk, "quantity": 1},
            {"offer_id": other_offer.pk, "quantity": 2},
        ]}, format="json")
        self.assertEqual((response.status_code, response.data["code"]), (409, "insufficient_capacity"))
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(OrderItem.objects.count(), 0)
        self.assertEqual(AuditLog.objects.filter(entity="orders").count(), 0)
        self.assertEqual(self.availability(), 2)

    def test_payment_rolls_back_when_ticket_issue_fails(self):
        order_id = self.reserve_api().data["id"]
        with connection.cursor() as cursor:
            cursor.execute("""
                CREATE FUNCTION test_fail_issue() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN
                    IF EXISTS (SELECT 1 FROM tickets WHERE order_item_id = NEW.order_item_id) THEN
                        RAISE EXCEPTION 'controlled ticket issue error';
                    END IF;
                    RETURN NEW;
                END
                $$;
                CREATE TRIGGER test_fail_issue BEFORE INSERT ON tickets
                FOR EACH ROW EXECUTE FUNCTION test_fail_issue();
            """)
        try:
            with self.assertRaisesMessage(DatabaseError, "controlled ticket issue error"):
                services.pay(self.buyer.pk, order_id, "controlled-error", "success")
        finally:
            with connection.cursor() as cursor:
                cursor.execute("DROP TRIGGER test_fail_issue ON tickets; DROP FUNCTION test_fail_issue()")
        self.assertEqual(Order.objects.get(pk=order_id).status, "pending")
        self.assertEqual(Payment.objects.count(), 0)
        self.assertEqual(Ticket.objects.count(), 0)
        self.assertEqual(self.availability(), 0)

    def test_database_rejects_reducing_quota_and_paid_without_payment(self):
        order_id = self.reserve_api().data["id"]
        with self.assertRaises(DatabaseError) as quota_error:
            Offer.objects.filter(pk=self.offer.pk).update(capacity=1)
        self.assertEqual(quota_error.exception.__cause__.sqlstate, "P1001")
        with self.assertRaises(DatabaseError) as incomplete_order:
            with transaction.atomic():
                Order.objects.filter(pk=order_id).update(status="paid", paid_at=timezone.now())
        self.assertEqual(incomplete_order.exception.__cause__.sqlstate, "23514")
        self.assertEqual(Order.objects.get(pk=order_id).status, "pending")

    def test_database_rejects_nonexistent_offer_and_invalid_quantity(self):
        self.assertEqual(self.reserve_api(quantity=0).status_code, 400)
        response = self.client.post("/api/orders/", {"items": [
            {"offer_id": self.offer.pk + 100, "quantity": 1},
        ]}, format="json")
        self.assertEqual(response.status_code, 404)
        self.assertFalse(Order.objects.exists())

    def test_parallel_connections_wait_then_recheck_last_ticket(self):
        self.offer.capacity = 1
        self.offer.save(update_fields=["capacity"])
        started = Queue()
        items = [{"offer_id": self.offer.pk, "quantity": 1}]

        def reserve_concurrently():
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_backend_pid(), available_tickets(%s)", [self.offer.pk])
                    started.put(cursor.fetchone())
                services.reserve(self.other.pk, items)
            except DatabaseError as exc:
                return exc.__cause__.sqlstate
            finally:
                connections.close_all()
            return "unexpected_success"

        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid(), available_tickets(%s)", [self.offer.pk])
                winner_pid, first_seen = cursor.fetchone()
                winner = services.reserve(self.buyer.pk, items)
                attempt = pool.submit(reserve_concurrently)
                waiting_pid, second_seen = started.get(timeout=2)
                self.assertNotEqual(winner_pid, waiting_pid)
                self.assertEqual((first_seen, second_seen), (1, 1))
                deadline = monotonic() + 2
                while True:
                    cursor.execute("SELECT pg_blocking_pids(%s)", [waiting_pid])
                    if winner_pid in cursor.fetchone()[0]:
                        break
                    self.assertLess(monotonic(), deadline, "Второе подключение не дождалось блокировки")
                    sleep(0.01)
            self.assertEqual(attempt.result(timeout=5), "P1001")
        self.assertEqual(list(Order.objects.values_list("pk", flat=True)), [winner])
        self.assertEqual(self.availability(), 0)

    def test_quota_reduction_waits_for_in_flight_booking(self):
        self.offer.capacity = 2
        self.offer.save(update_fields=["capacity"])
        started = Queue()

        def reduce_capacity():
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_backend_pid()")
                    started.put(cursor.fetchone()[0])
                Offer.objects.filter(pk=self.offer.pk).update(capacity=1)
            except DatabaseError as exc:
                return exc.__cause__.sqlstate
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                booking_pid = cursor.fetchone()[0]
                services.reserve(self.buyer.pk, [{"offer_id": self.offer.pk, "quantity": 2}])
                reduction = pool.submit(reduce_capacity)
                waiting_pid = started.get(timeout=2)
                deadline = monotonic() + 2
                while True:
                    cursor.execute("SELECT pg_blocking_pids(%s)", [waiting_pid])
                    if booking_pid in cursor.fetchone()[0]:
                        break
                    self.assertLess(monotonic(), deadline, "Снижение квоты не дождалось блокировки")

            self.assertEqual(reduction.result(timeout=5), "P1001")
        self.offer.refresh_from_db()
        self.assertEqual((self.offer.capacity, Order.objects.count(), self.availability()), (2, 1, 0))
