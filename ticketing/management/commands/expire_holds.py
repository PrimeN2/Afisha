from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
    help = "Записать в историю истечение срока бронирования."

    def handle(self, *args, **options):
        with connection.cursor() as cursor:
            cursor.execute("""
                UPDATE orders SET status = 'expired'
                WHERE status = 'pending' AND expires_at <= statement_timestamp()
            """)
            count = cursor.rowcount
        self.stdout.write(f"Просрочено заказов: {count}.")
