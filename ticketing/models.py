from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Now


class Venue(models.Model):
    id = models.BigAutoField(primary_key=True, db_column="venue_id")
    name = models.CharField(max_length=150)
    city = models.CharField(max_length=120)
    address = models.CharField(max_length=240)

    class Meta:
        db_table = "venues"
        constraints = [
            models.UniqueConstraint(fields=["city", "name"], name="venues_city_name_unique"),
        ]


class Event(models.Model):
    id = models.BigAutoField(primary_key=True, db_column="event_id")
    venue = models.ForeignKey(Venue, on_delete=models.PROTECT, related_name="events")
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, db_default="")
    is_published = models.BooleanField(db_default=True)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()

    class Meta:
        db_table = "events"
        indexes = [
            models.Index(
                fields=["venue", "starts_at", "id"], condition=Q(is_published=True),
                name="events_public_venue_start",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(ends_at__gt=F("starts_at")), name="events_time_range_valid"
            ),
            models.UniqueConstraint(
                fields=["venue", "title", "starts_at"], name="events_slot_unique"
            ),
        ]


class TicketCategory(models.Model):
    id = models.BigAutoField(primary_key=True, db_column="category_id")
    name = models.CharField(max_length=80, unique=True)
    description = models.TextField(null=True, blank=True)

    class Meta:
        db_table = "ticket_categories"


class Offer(models.Model):
    id = models.BigAutoField(primary_key=True, db_column="offer_id")
    event = models.ForeignKey(Event, on_delete=models.PROTECT, related_name="offers")
    category = models.ForeignKey(TicketCategory, on_delete=models.PROTECT, related_name="offers")
    price = models.DecimalField(max_digits=10, decimal_places=2)
    capacity = models.PositiveIntegerField()

    class Meta:
        db_table = "event_ticket_types"
        constraints = [
            models.UniqueConstraint(fields=["event", "category"], name="offers_event_category_unique"),
            models.CheckConstraint(condition=Q(price__gt=0), name="offers_price_positive"),
            models.CheckConstraint(condition=Q(capacity__gt=0), name="offers_capacity_positive"),
        ]


class Customer(models.Model):
    id = models.BigAutoField(primary_key=True, db_column="customer_id")
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="customer_profile", null=True, blank=True,
    )
    email = models.EmailField(unique=True)
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    registered_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = "customers"


class OrderStatus(models.TextChoices):
    PENDING = "pending", "Ожидает оплаты"
    PAID = "paid", "Оплачен"
    CANCELLED = "cancelled", "Отменён"
    EXPIRED = "expired", "Просрочен"
    FAILED = "failed", "Неуспешный исторический заказ"


class Order(models.Model):
    id = models.BigAutoField(primary_key=True, db_column="order_id")
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="orders")
    reference = models.CharField(max_length=100, unique=True)
    status = models.CharField(max_length=12, choices=OrderStatus.choices, db_default="pending")
    created_at = models.DateTimeField(db_default=Now())
    expires_at = models.DateTimeField()
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "orders"
        indexes = [
            models.Index(fields=["customer", "-created_at", "-id"], name="orders_customer_recent"),
            models.Index(
                fields=["paid_at"], condition=Q(status="paid"), name="orders_paid_by_time",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=OrderStatus.values), name="orders_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(expires_at__gt=F("created_at")), name="orders_expiry_valid"
            ),
            models.CheckConstraint(
                condition=(
                    Q(status="paid", paid_at__isnull=False,
                      paid_at__gte=F("created_at"), paid_at__lt=F("expires_at"))
                    | (~Q(status="paid") & Q(paid_at__isnull=True))
                ),
                name="orders_paid_at_matches_status",
            ),
        ]


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="items")
    offer = models.ForeignKey(Offer, on_delete=models.PROTECT, related_name="order_items")
    quantity = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        db_table = "order_items"
        constraints = [
            models.UniqueConstraint(
                fields=["order", "offer", "unit_price"], name="items_order_offer_price_unique"
            ),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="items_quantity_positive"),
            models.CheckConstraint(condition=Q(unit_price__gt=0), name="items_price_positive"),
        ]


class Ticket(models.Model):
    id = models.BigAutoField(primary_key=True, db_column="ticket_id")
    ticket_code = models.CharField(max_length=100, unique=True)
    order_item = models.ForeignKey(OrderItem, on_delete=models.PROTECT, related_name="tickets")
    issued_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = "tickets"


class PaymentOutcome(models.TextChoices):
    SUCCESS = "success", "Успех"
    DECLINE = "decline", "Отказ"


class Payment(models.Model):
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="payments")
    idempotency_key = models.CharField(max_length=64)
    outcome = models.CharField(max_length=8, choices=PaymentOutcome.choices)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = "payments"
        constraints = [
            models.UniqueConstraint(
                fields=["order", "idempotency_key"], name="payments_order_key_unique"
            ),
            models.UniqueConstraint(
                fields=["order"], condition=Q(outcome="success"), name="payments_one_success"
            ),
            models.CheckConstraint(condition=Q(amount__gt=0), name="payments_amount_positive"),
            models.CheckConstraint(
                condition=Q(outcome__in=PaymentOutcome.values), name="payments_outcome_valid"
            ),
        ]


class AuditLog(models.Model):
    entity = models.CharField(max_length=40)
    record_id = models.BigIntegerField()
    operation = models.CharField(max_length=6)
    changed_at = models.DateTimeField(db_default=Now())
    database_user = models.CharField(max_length=63)
    old_data = models.JSONField(null=True)
    new_data = models.JSONField(null=True)

    class Meta:
        db_table = "audit_log"
