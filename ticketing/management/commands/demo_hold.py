from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connection, transaction
from django.db.models.functions import Now
from django.utils import timezone

from ticketing import services
from ticketing.management.helpers import lock_command
from ticketing.models import Customer, Event, Offer, Order, OrderStatus, TicketCategory, Venue


DEMO_TITLE = "Демонстрация активной брони"
DEMO_EMAIL = "demo-hold@example.test"


class Command(BaseCommand):
    help = "Подготовить действующую бронь для показа на защите."

    def handle(self, *args, **options):
        with transaction.atomic():
            with connection.cursor() as cursor:
                lock_command(cursor, "afisha_demo_hold")
            venue, _ = Venue.objects.get_or_create(
                name="Учебный зал", city="Москва", defaults={"address": "Театральная улица, 20"},
            )
            category, _ = TicketCategory.objects.get_or_create(name="Партер")
            buyer, _ = Customer.objects.get_or_create(
                email=DEMO_EMAIL, defaults={"first_name": "Анна", "last_name": "Демонстрационная"},
            )

            now = timezone.now()
            event = Event.objects.filter(
                venue=venue, title=DEMO_TITLE, is_published=True,
                starts_at__gte=now + settings.HOLD_TTL,
            ).order_by("starts_at", "id").first()
            if event is None:
                start = now + timedelta(days=7)
                event = Event.objects.create(
                    venue=venue, title=DEMO_TITLE, starts_at=start,
                    ends_at=start + timedelta(hours=2), is_published=True,
                )
            offer, _ = Offer.objects.get_or_create(
                event=event, category=category, defaults={"price": Decimal("1500.00"), "capacity": 2},
            )
            order = Order.objects.filter(
                customer=buyer, items__offer=offer, status=OrderStatus.PENDING, expires_at__gt=Now(),
            ).order_by("-expires_at").first()
            if order is None:
                order_id = services.reserve(buyer.pk, [{"offer_id": offer.pk, "quantity": 1}])
                order = Order.objects.get(pk=order_id)

        until = timezone.localtime(order.expires_at).isoformat(timespec="seconds")
        self.stdout.write(f"«{DEMO_TITLE}», мероприятие #{event.pk}, предложение #{offer.pk}.")
        self.stdout.write(f"Заказ #{order.pk}, customer_id={buyer.pk}, статус pending до {until}.")
