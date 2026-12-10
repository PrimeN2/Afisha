import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.models.functions import Now


def migrate_orders(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("""
            SELECT o.order_id
            FROM orders o
            WHERE (o.status = 'paid') <>
                EXISTS (SELECT 1 FROM tickets t WHERE t.order_id = o.order_id)
            LIMIT 1
        """)
        if invalid := cursor.fetchone():
            raise RuntimeError(f"Заказ {invalid[0]} имеет несовместимые статус и билеты")
        cursor.execute("""
            SELECT f.offer_id
            FROM event_ticket_types f JOIN tickets t USING (event_id, category_id)
            GROUP BY f.offer_id
            HAVING count(*) > f.capacity
            LIMIT 1
        """)
        if invalid := cursor.fetchone():
            raise RuntimeError(f"Для предложения {invalid[0]} превышена квота")

        cursor.execute("""
            UPDATE orders
            SET expires_at = created_at + interval '15 minutes',
                paid_at = CASE WHEN status = 'paid' THEN created_at END
        """)
        cursor.execute("""
            INSERT INTO order_items (order_id, offer_id, quantity, unit_price)
            SELECT t.order_id, f.offer_id, count(*)::integer, t.price_at_purchase
            FROM tickets t JOIN event_ticket_types f USING (event_id, category_id)
            GROUP BY t.order_id, f.offer_id, t.price_at_purchase
        """)
        cursor.execute("""
            UPDATE tickets t
            SET order_item_id = i.id
            FROM order_items i JOIN event_ticket_types f USING (offer_id)
            WHERE (t.order_id, t.event_id, t.category_id, t.price_at_purchase)
                = (i.order_id, f.event_id, f.category_id, i.unit_price)
        """)
        cursor.execute("""
            INSERT INTO payments (order_id, idempotency_key, outcome, amount, created_at)
            SELECT o.order_id, 'legacy-import', 'success', sum(i.quantity * i.unit_price), o.paid_at
            FROM orders o JOIN order_items i USING (order_id)
            WHERE o.status = 'paid'
            GROUP BY o.order_id
        """)
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")


class Migration(migrations.Migration):
    dependencies = [
        ("ticketing", "0001_legacy"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            "event", "description", models.TextField(blank=True, db_default="")
        ),
        migrations.AddField("event", "is_published", models.BooleanField(db_default=True)),
        migrations.AddField(
            "customer",
            "user",
            models.OneToOneField(
                blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name="customer_profile", to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.RemoveConstraint("order", "legacy_orders_status"),
        migrations.RenameField("order", "payment_reference", "reference"),
        migrations.RenameField("order", "purchased_at", "created_at"),
        migrations.AddField("order", "expires_at", models.DateTimeField(null=True)),
        migrations.AddField("order", "paid_at", models.DateTimeField(blank=True, null=True)),
        migrations.AlterField(
            "order", "status",
            models.CharField(
                choices=[
                    ("pending", "Ожидает оплаты"), ("paid", "Оплачен"),
                    ("cancelled", "Отменён"), ("expired", "Просрочен"),
                    ("failed", "Неуспешный исторический заказ"),
                ],
                db_default="pending", max_length=12,
            ),
        ),
        migrations.CreateModel(
            name="OrderItem",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("quantity", models.PositiveIntegerField()),
                ("unit_price", models.DecimalField(decimal_places=2, max_digits=10)),
                ("order", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="items", to="ticketing.order")),
                ("offer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="order_items", to="ticketing.offer")),
            ],
            options={
                "db_table": "order_items",
                "constraints": [
                    models.UniqueConstraint(fields=("order", "offer", "unit_price"), name="items_order_offer_price_unique"),
                    models.CheckConstraint(condition=models.Q(quantity__gt=0), name="items_quantity_positive"),
                    models.CheckConstraint(condition=models.Q(unit_price__gt=0), name="items_price_positive"),
                ],
            },
        ),
        migrations.CreateModel(
            name="Payment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("idempotency_key", models.CharField(max_length=64)),
                ("outcome", models.CharField(choices=[("success", "Успех"), ("decline", "Отказ")], max_length=8)),
                ("amount", models.DecimalField(decimal_places=2, max_digits=14)),
                ("created_at", models.DateTimeField(db_default=Now())),
                ("order", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="payments", to="ticketing.order")),
            ],
            options={
                "db_table": "payments",
                "constraints": [
                    models.UniqueConstraint(fields=("order", "idempotency_key"), name="payments_order_key_unique"),
                    models.UniqueConstraint(fields=("order",), condition=models.Q(outcome="success"), name="payments_one_success"),
                    models.CheckConstraint(condition=models.Q(amount__gt=0), name="payments_amount_positive"),
                    models.CheckConstraint(condition=models.Q(outcome__in=["success", "decline"]), name="payments_outcome_valid"),
                ],
            },
        ),
        migrations.AddField(
            "ticket", "order_item",
            models.ForeignKey(
                null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name="tickets", to="ticketing.orderitem",
            ),
        ),
        migrations.RunPython(migrate_orders),
        migrations.AlterField("order", "expires_at", models.DateTimeField()),
        migrations.AlterField(
            "ticket", "order_item",
            models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                              related_name="tickets", to="ticketing.orderitem"),
        ),
        migrations.RunSQL("ALTER TABLE tickets DROP CONSTRAINT legacy_ticket_offer"),
        migrations.RemoveConstraint("ticket", "legacy_tickets_price_positive"),
        migrations.RemoveField("ticket", "category"),
        migrations.RemoveField("ticket", "event"),
        migrations.RemoveField("ticket", "order"),
        migrations.RemoveField("ticket", "price_at_purchase"),
        migrations.AddConstraint(
            "order", models.CheckConstraint(
                condition=models.Q(status__in=["pending", "paid", "cancelled", "expired", "failed"]),
                name="orders_status_valid",
            ),
        ),
        migrations.AddConstraint(
            "order", models.CheckConstraint(
                condition=models.Q(expires_at__gt=models.F("created_at")), name="orders_expiry_valid",
            ),
        ),
        migrations.AddConstraint(
            "order", models.CheckConstraint(
                condition=(
                    models.Q(status="paid", paid_at__isnull=False,
                             paid_at__gte=models.F("created_at"), paid_at__lt=models.F("expires_at"))
                    | (~models.Q(status="paid") & models.Q(paid_at__isnull=True))
                ),
                name="orders_paid_at_matches_status",
            ),
        ),
    ]
