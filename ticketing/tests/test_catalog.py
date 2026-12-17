from base64 import b64encode
from datetime import timedelta
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from ticketing.models import Event, TicketCategory, Venue


class CatalogTests(TransactionTestCase):
    def test_staff_creates_event_with_offer_and_public_uses_catalog(self):
        admin = get_user_model().objects.create_user("organizer", is_staff=True)
        staff = APIClient()
        staff.force_authenticate(admin)
        public = APIClient()

        payload = {"name": "Камерный зал", "city": "Москва", "address": "Арбат, 8"}
        self.assertIn(public.post("/api/venues/", payload, format="json").status_code, {401, 403})
        venue = staff.post("/api/venues/", payload, format="json")
        self.assertEqual(venue.status_code, 201, venue.data)
        category = staff.post("/api/ticket-categories/", {"name": "Балкон"}, format="json")
        self.assertEqual(category.status_code, 201, category.data)
        start = timezone.now() + timedelta(days=3)
        offer = {"category": category.data["id"], "price": "1200.00", "capacity": 10}
        event = {
            "title": "Вечер джаза", "venue": venue.data["id"], "starts_at": start.isoformat(),
            "ends_at": (start + timedelta(hours=2)).isoformat(), "offers": [offer, offer],
        }
        self.assertEqual(staff.post("/api/events/", event, format="json").status_code, 400)
        self.assertEqual(Event.objects.count(), 0)
        created = staff.post("/api/events/", {**event, "offers": [offer]}, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        event_id, offer_id = created.data["id"], created.data["offers"][0]["id"]
        response = public.get("/api/events/", {
            "city": "Москва", "category_id": category.data["id"], "search": "джаза",
            "has_available": "true", "page_size": 1, "ordering": "-starts_at",
        })
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["offers"][0]["available"], 10)
        self.assertEqual(public.get("/api/events/", {"city": "Казань"}).data["count"], 0)

        same_boundary = public.get("/api/events/", {
            "starts_from": start.isoformat(), "starts_before": start.isoformat(),
        })
        self.assertEqual(same_boundary.status_code, 400)
        self.assertEqual(public.get("/api/events/", {
            "starts_from": start.isoformat(),
        }).data["count"], 1)
        self.assertEqual(public.get("/api/events/", {
            "starts_before": start.isoformat(),
        }).data["count"], 0)

        changed = staff.patch(f"/api/offers/{offer_id}/", {"capacity": 9}, format="json")
        self.assertEqual((changed.status_code, changed.data["available"]), (200, 9))
        invalid = staff.patch(f"/api/events/{event_id}/", {"ends_at": start.isoformat()}, format="json")
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(staff.delete(f"/api/venues/{venue.data['id']}/").status_code, 409)
        self.assertEqual(staff.delete(f"/api/offers/{offer_id}/").status_code, 204)
        self.assertEqual(staff.delete(f"/api/events/{event_id}/").status_code, 204)
        self.assertEqual(staff.delete(f"/api/venues/{venue.data['id']}/").status_code, 204)
        self.assertTrue(TicketCategory.objects.filter(pk=category.data["id"]).exists())

    def test_customer_registration_basic_auth_and_profile_update(self):
        client = APIClient()
        password = token_urlsafe(24)
        payload = {
            "username": "buyer1", "password": password, "email": "Buyer1@example.test",
            "first_name": "Анна", "last_name": "Петрова",
        }
        response = client.post("/api/customers/", payload, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertNotIn("password", response.data)
        user = get_user_model().objects.get(username=payload["username"])
        self.assertTrue(user.check_password(password))
        credentials = b64encode(f"buyer1:{password}".encode()).decode()
        client.credentials(HTTP_AUTHORIZATION=f"Basic {credentials}")
        self.assertEqual(client.get("/api/customers/me/").data["email"], "buyer1@example.test")
        self.assertEqual(client.patch("/api/customers/me/", {"first_name": "Алина"}, format="json")
                         .data["first_name"], "Алина")
        self.assertEqual(client.get("/api/reports/").status_code, 403)

    def test_registration_normalizes_before_checking_unique_email(self):
        client = APIClient()
        payload = {
            "username": "first_buyer",
            "password": token_urlsafe(24),
            "email": "  First@example.test  ",
            "first_name": "Анна",
            "last_name": "Петрова",
        }
        first = client.post("/api/customers/", payload, format="json")
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(first.data["email"], "first@example.test")
        second = client.post("/api/customers/", {
            **payload, "username": "second_buyer", "email": "FIRST@example.test",
        }, format="json")
        self.assertEqual(second.status_code, 400)
        self.assertIn("email", second.data)
        self.assertFalse(get_user_model().objects.filter(username="second_buyer").exists())

    def test_registration_reports_weak_password_under_password_field(self):
        response = APIClient().post("/api/customers/", {
            "username": "buyer",
            "password": "12345678",
            "email": "buyer@example.test",
            "first_name": "Анна",
            "last_name": "Петрова",
        }, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.data)

    def test_csv_import_rolls_back_batch_on_bad_row(self):
        venue = Venue.objects.create(name="Сцена", city="Казань", address="Театральная, 1")
        with TemporaryDirectory() as directory:
            path = Path(directory) / "events.csv"
            valid = (
                "venue_id,title,starts_at,ends_at\n"
                f"{venue.pk},Импорт,2027-01-10T12:00:00+03:00,2027-01-10T14:00:00+03:00\n"
            )
            path.write_text(valid + "9999,Ошибочный,2027-01-11T12:00:00+03:00,2027-01-11T14:00:00+03:00\n",
                            encoding="utf-8")
            with self.assertRaisesMessage(CommandError, "Строка 3"):
                call_command("import_events", str(path))
            self.assertFalse(Event.objects.exists())
            path.write_text(valid, encoding="utf-8")
            call_command("import_events", str(path))
            self.assertTrue(Event.objects.filter(title="Импорт").exists())
