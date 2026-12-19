from datetime import datetime, timedelta, timezone as tz
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import transaction
from django.test import SimpleTestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.test import APIClient

from ticketing import services
from ticketing.tests import factories
from ticketing.models import Customer, Order, OrderItem, Payment, Ticket
from ticketing.reports import REPORTS, run_report, validated_report_params


class ReportParameterTests(SimpleTestCase):
    def test_report_defaults_and_pagination(self):
        self.assertEqual(validated_report_params("availability", {}), {"limit": 20, "offset": 0})
        params = validated_report_params("orders", {"customer_id": "7", "limit": "2", "offset": "5"})
        self.assertEqual(params, {"customer_id": 7, "limit": 2, "offset": 5})

    def test_report_pagination_enforces_maximum_limit_and_offset(self):
        params = validated_report_params("availability", {"limit": "100", "offset": "2147483647"})
        self.assertEqual(params, {"limit": 100, "offset": 2147483647})
        for values in ({"limit": "101"}, {"offset": "2147483648"}):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                validated_report_params("availability", values)

    def test_unknown_report_is_rejected_before_parsing(self):
        with self.assertRaises(NotFound):
            validated_report_params("missing", {"limit": "-1"})

    def test_filters_are_checked_for_the_selected_report(self):
        with self.assertRaises(ValidationError) as error:
            validated_report_params("availability", {"customer_id": "7", "paid_from": "2026-01-01"})
        self.assertEqual(list(error.exception.detail["filters"]), ["customer_id", "paid_from"])

    def test_invalid_report_date_bounds_are_rejected(self):
        with self.assertRaises(ValidationError):
            validated_report_params("revenue", {
                "paid_from": "2026-03-01T00:00:00Z",
                "paid_before": "2026-02-01T00:00:00Z",
            })


class ReportTests(TransactionTestCase):
    def setUp(self):
        self.customer = Customer.objects.create(
            email="reports@example.test", first_name="Анна", last_name="Петрова",
        )
        venue = factories.venue(city="Москва")
        self.event = factories.event(venue, "Джаз")
        self.empty = factories.event(venue, "Лекция", starts_at=self.event.starts_at)
        self.offer = factories.offer(self.event, "VIP", capacity=8, price=180)
        factories.offer(self.empty, self.offer.category, capacity=8, price=180)
        self.sale("jan", datetime(2026, 1, 15, 10, tzinfo=tz.utc), 2, 100)
        self.sale("mar", datetime(2026, 3, 10, 10, tzinfo=tz.utc), 1, 150)
        services.reserve(self.customer.pk, [{"offer_id": self.offer.pk, "quantity": 2}])

    @transaction.atomic
    def sale(self, reference, at, quantity, unit_price):
        order = Order.objects.create(
            customer=self.customer, reference=reference, created_at=at, status="paid",
            paid_at=at + timedelta(minutes=1), expires_at=at + timedelta(minutes=15),
        )
        item = OrderItem.objects.create(order=order, offer=self.offer, quantity=quantity, unit_price=unit_price)
        Payment.objects.create(order=order, outcome="success", idempotency_key="test",
                               amount=quantity * unit_price, created_at=order.paid_at)
        Ticket.objects.bulk_create([
            Ticket(ticket_code=f"{reference}-{n}", order_item=item) for n in range(quantity)
        ])

    def test_occupancy_outer_join_and_window_rank(self):
        first, second = run_report("occupancy")["results"]
        self.assertEqual(first["event_id"], self.event.pk)
        self.assertEqual((first["sold"], first["reserved"], first["available"], first["venue_rank"]), (3, 2, 3, 1))
        self.assertEqual(Decimal(first["sold_pct"]), Decimal("37.50"))
        self.assertEqual(Decimal(first["revenue"]), Decimal("350.00"))
        self.assertEqual((second["event_id"], second["sold"], second["venue_rank"]), (self.empty.pk, 0, 2))
        self.assertEqual([row["event_id"] for row in run_report("events-without-sales")["results"]], [self.empty.pk])

    def test_monthly_trends_include_gap_and_known_cumulative_sales(self):
        jan, feb, mar = run_report("sales-trends")["results"]
        self.assertEqual([row["sales_month"].month for row in [jan, feb, mar]], [1, 2, 3])
        self.assertEqual([Decimal(row["revenue"]) for row in [jan, feb, mar]], [200, 0, 150])
        self.assertIsNone(jan["change_from_previous_month"])
        self.assertEqual(Decimal(feb["change_from_previous_month"]), -200)
        self.assertEqual(Decimal(mar["cumulative_revenue"]), 350)

    def test_revenue_and_refresh_materialized_view(self):
        rows = run_report("revenue", event_id=self.event.pk)["results"]
        self.assertEqual(rows[0]["sold_tickets"], 3)
        self.assertEqual(Decimal(rows[0]["revenue"]), 350)
        self.assertFalse(run_report("revenue", min_revenue=Decimal(351))["results"])
        call_command("refresh_reports")
        months = run_report("monthly-sales")["results"]
        self.assertEqual([Decimal(row["revenue"]) for row in months], [200, 150])
        self.sale("mar-2", datetime(2026, 3, 15, 10, tzinfo=tz.utc), 1, 120)
        self.assertEqual(Decimal(run_report("monthly-sales")["results"][1]["revenue"]), 150)
        call_command("refresh_reports")
        self.assertEqual(Decimal(run_report("monthly-sales")["results"][1]["revenue"]), 270)

    def test_every_report_is_available_to_staff(self):
        admin = get_user_model().objects.create_user("report-staff", is_staff=True)
        client = APIClient()
        client.force_authenticate(admin)
        self.assertEqual(len(client.get("/api/reports/").data), 8)
        for name in REPORTS:
            with self.subTest(name=name):
                result = client.get(f"/api/reports/{name}/", {"limit": 1})
                self.assertEqual(result.status_code, 200, result.data)
                self.assertLessEqual(len(result.data["results"]), 1)
