from .models import Ticket


def tickets_with_details():
    return Ticket.objects.select_related("order_item__offer__event", "order_item__offer__category").order_by("id")
