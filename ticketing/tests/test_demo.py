from io import StringIO

from django.core.management import call_command
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from ticketing.management.commands.demo_hold import DEMO_EMAIL, DEMO_TITLE
from ticketing.models import Order


class DemoTests(TransactionTestCase):
    def test_seed_contains_active_holds_for_future_events(self):
        call_command("seed_data", stdout=StringIO())
        self.assertEqual(Order.objects.count(), 400)
        self.assertTrue(Order.objects.filter(
            status="pending", expires_at__gt=timezone.now(), items__offer__event__starts_at__gt=timezone.now(),
        ).exists())

    def test_demo_hold_reserves_one_ticket_and_reuses_active_order(self):
        call_command("demo_hold", stdout=StringIO())
        order = Order.objects.get(customer__email=DEMO_EMAIL)
        self.assertEqual(order.status, "pending")
        self.assertGreater(order.expires_at, timezone.now())

        call_command("demo_hold", stdout=StringIO())
        self.assertEqual(list(Order.objects.values_list("pk", flat=True)), [order.pk])
        catalog = APIClient().get("/api/events/", {"search": DEMO_TITLE})
        self.assertEqual(catalog.status_code, 200, catalog.data)
        offer = catalog.data["results"][0]["offers"][0]
        self.assertEqual((offer["capacity"], offer["available"]), (2, 1))
