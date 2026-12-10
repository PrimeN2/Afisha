from pathlib import Path
from uuid import uuid4

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, connections
from psycopg import sql


FIXTURES = Path(__file__).resolve().parents[3] / "db" / "legacy"


def snapshot(cursor, *, legacy):
    fields = "payment_reference, purchased_at" if legacy else "reference, created_at"
    cursor.execute(f"SELECT order_id, customer_id, status, {fields} FROM orders ORDER BY order_id")
    orders = cursor.fetchall()
    if legacy:
        cursor.execute("""
            SELECT ticket_id, ticket_code, order_id, event_id, category_id, price_at_purchase, issued_at
            FROM tickets ORDER BY ticket_id
        """)
    else:
        cursor.execute("""
            SELECT ticket_id, ticket_code, i.order_id, f.event_id, f.category_id, i.unit_price, issued_at
            FROM tickets t JOIN order_items i ON i.id = t.order_item_id
            JOIN event_ticket_types f USING (offer_id) ORDER BY ticket_id
        """)
    return orders, cursor.fetchall()


class Command(BaseCommand):
    help = "Проверить миграцию на исходных данных лабораторных в новой временной базе."

    def handle(self, *args, **options):
        database = f"afisha_legacy_check_{uuid4().hex[:12]}"
        alias = "legacy_check"
        with connection.cursor() as cursor:
            cursor.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
        connections.databases[alias] = {**connection.settings_dict, "NAME": database}
        legacy_connection = connections[alias]
        try:
            call_command("migrate", "ticketing", "0001", database=alias, verbosity=0)
            with legacy_connection.cursor() as cursor:
                for name in ("data.sql", "data_update.sql", "lab2_dml.sql"):
                    cursor.execute((FIXTURES / name).read_text(encoding="utf-8"))
                before = snapshot(cursor, legacy=True)

            call_command("migrate", database=alias, verbosity=0)
            with legacy_connection.cursor() as cursor:
                after = snapshot(cursor, legacy=False)
                cursor.execute("SELECT count(*), sum(amount) FROM payments WHERE outcome = 'success'")
                paid_orders, revenue = cursor.fetchone()
            if before != after:
                raise CommandError("Идентификаторы, значения заказов или билетов изменились.")
            if paid_orders != sum(row[2] == "paid" for row in before[0]):
                raise CommandError("Количество успешных платежей не совпало с числом оплаченных заказов.")
            if revenue != sum(row[5] for row in before[1]):
                raise CommandError("Выручка после миграции отличается от суммы исходных цен.")
            self.stdout.write(
                f"Миграция проверена: {len(after[0])} заказов, {len(after[1])} билета, "
                f"{paid_orders} успешных платежей, {revenue} ₽. Исходные строки совпали."
            )
        finally:
            legacy_connection.close()
            with connection.cursor() as cursor:
                cursor.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(database)))
