from django.core.management.base import BaseCommand
from django.db import connection, transaction
from psycopg import sql


class Command(BaseCommand):
    help = "Выдать роли REST API доступ к каталогу и операциям с заказами."

    @transaction.atomic
    def handle(self, *args, **options):
        role = sql.Identifier("afisha_app")
        with connection.cursor() as cursor:
            for statement in (
                "GRANT USAGE ON SCHEMA public TO {}",
                """GRANT SELECT ON venues, events, ticket_categories, event_ticket_types,
                   customers, orders, order_items, payments, tickets, auth_user, django_migrations,
                   v_order_details, v_event_availability, mv_monthly_sales TO {}""",
                "GRANT INSERT, UPDATE, DELETE ON venues, events, ticket_categories, event_ticket_types TO {}",
                "GRANT INSERT ON auth_user TO {}",
                "GRANT UPDATE (password) ON auth_user TO {}",
                "GRANT INSERT ON customers TO {}",
                "GRANT UPDATE (email, first_name, last_name) ON customers TO {}",
                """GRANT EXECUTE ON FUNCTION reserve_order(bigint, jsonb),
                   pay_order(bigint, bigint, text, text), cancel_order(bigint, bigint) TO {}""",
            ):
                cursor.execute(sql.SQL(statement).format(role))
            for table, field in (
                ("venues", "venue_id"), ("events", "event_id"),
                ("ticket_categories", "category_id"), ("event_ticket_types", "offer_id"),
                ("customers", "customer_id"), ("auth_user", "id"),
            ):
                cursor.execute("SELECT pg_get_serial_sequence(%s, %s)", [table, field])
                schema, sequence = cursor.fetchone()[0].split(".", 1)
                cursor.execute(sql.SQL("GRANT USAGE ON SEQUENCE {} TO {}").format(
                    sql.Identifier(schema, sequence), role
                ))
        self.stdout.write("Права afisha_app настроены.")
