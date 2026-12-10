from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
    help = "Обновить снимок помесячных продаж."

    def handle(self, *args, **options):
        with connection.cursor() as cursor:
            cursor.execute("REFRESH MATERIALIZED VIEW CONCURRENTLY mv_monthly_sales")
        self.stdout.write("Помесячные продажи обновлены.")
