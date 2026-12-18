from django.core.management.base import BaseCommand

from ticketing.management.helpers import execute_counted_update


class Command(BaseCommand):
    help = "Записать в историю истечение срока бронирования."

    def handle(self, *args, **options):
        count = execute_counted_update("""
            UPDATE orders SET status = 'expired'
            WHERE status = 'pending' AND expires_at <= statement_timestamp()
        """)
        self.stdout.write(f"Просрочено заказов: {count}.")
