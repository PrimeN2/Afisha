from django.db.models import BigIntegerField, CharField, DecimalField, F, Func, Prefetch

from .models import Event, Offer, Order, OrderItem, Payment, Ticket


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


def customer_orders(customer):
    return Order.objects.filter(customer=customer).annotate(
        total=Func(F("id"), function="order_total", output_field=DecimalField()),
        effective_status=Func(
            F("status"), F("expires_at"),
            function="effective_order_status",
            output_field=CharField(max_length=12),
        ),
    ).prefetch_related(
        Prefetch("items", queryset=OrderItem.objects.select_related("offer__event", "offer__category").order_by("id")),
        Prefetch("payments", queryset=Payment.objects.order_by("id")),
    )
