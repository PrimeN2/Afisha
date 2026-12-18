from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from ticketing.models import Customer, Event, Offer, TicketCategory, Venue


def authenticated_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def buyer(username, *, first_name, last_name):
    user = get_user_model().objects.create_user(username)
    return Customer.objects.create(
        user=user, email=f"{username}@example.test", first_name=first_name, last_name=last_name,
    )


def venue(*, city, name="Сцена", address="Театральная, 1"):
    return Venue.objects.create(name=name, city=city, address=address)


def event(venue, title, *, starts_at=None):
    start = starts_at if starts_at is not None else timezone.now() + timedelta(days=2)
    return Event.objects.create(
        venue=venue, title=title, starts_at=start, ends_at=start + timedelta(hours=2),
    )


def offer(event, category, *, capacity, price):
    if isinstance(category, str):
        category = TicketCategory.objects.create(name=category)
    return Offer.objects.create(event=event, category=category, capacity=capacity, price=price)
