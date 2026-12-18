from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from ticketing.management.helpers import lock_command


SQL_FILE = Path(__file__).resolve().parents[2] / "sql" / "seed.sql"
SIZES = {"demo": 400, "bench": 30_000}


def seed_parameters(options):
    label = options["dataset"]
    count = options["orders"] if options["orders"] is not None else SIZES[label]
    if not 1 <= count <= 500_000:
        raise CommandError("--orders должен быть от 1 до 500000.")
    as_of = timezone.now()
    if options["as_of"]:
        try:
            as_of = parse_datetime(options["as_of"])
        except ValueError as exc:
            raise CommandError("Некорректное значение --as-of.") from exc
        if as_of is None or timezone.is_naive(as_of):
            raise CommandError("Укажите --as-of в ISO 8601 со смещением.")
    return label, count, as_of


class Command(BaseCommand):
    help = "Загрузить данные для защиты или отдельной базы для измерений."

    def add_arguments(self, parser):
        parser.add_argument("--dataset", choices=SIZES, default="demo")
        parser.add_argument("--orders", type=int, help="Число генерируемых заказов.")
        parser.add_argument("--as-of", help="Дата и время набора в ISO 8601 со смещением.")

    def handle(self, *args, **options):
        label = options["dataset"]
        label, count, as_of = seed_parameters(options)
        with transaction.atomic(), connection.cursor() as cursor:
            lock_command(cursor, "afisha_seed")
            cursor.execute("SELECT 1 FROM venues WHERE name = %s", [f"Учебная площадка [{label}:1]"])
            if cursor.fetchone():
                raise CommandError(f"Набор {label} уже загружен. Для повторного прогона создайте новую БД.")
            cursor.execute("""
                CREATE TEMP TABLE seed_parameters (
                    label text, order_count integer, as_of timestamptz
                ) ON COMMIT DROP
            """)
            cursor.execute("INSERT INTO seed_parameters VALUES (%s, %s, %s)", [label, count, as_of])
            cursor.execute(SQL_FILE.read_text(encoding="utf-8"))
            cursor.execute("""
                SELECT count(*) FROM orders o JOIN seed_orders s USING (reference)
            """)
            loaded = cursor.fetchone()[0]
            cursor.execute("REFRESH MATERIALIZED VIEW mv_monthly_sales")
        self.stdout.write(f"Набор {label} загружен. Создано заказов: {loaded}.")
