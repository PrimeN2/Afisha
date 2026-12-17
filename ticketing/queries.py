from django.db.models import BigIntegerField, F, Func, Prefetch

from .models import Event, Offer, Ticket


def tickets_with_details():
    return Ticket.objects.select_related("order_item__offer__event", "order_item__offer__category").order_by("id")


def offers_with_availability():
    return Offer.objects.select_related("category").annotate(
        available=Func(F("id"), function="available_tickets", output_field=BigIntegerField())
    ).order_by("id")


def catalog_offers(*, include_unpublished):
    queryset = offers_with_availability()
    return queryset if include_unpublished else queryset.filter(event__is_published=True)


def catalog_events(*, include_unpublished):
    queryset = Event.objects.select_related("venue").prefetch_related(
        Prefetch("offers", queryset=offers_with_availability())
    )
    return queryset if include_unpublished else queryset.filter(is_published=True)
