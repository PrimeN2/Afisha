import csv

from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from ticketing.models import Event, Venue


REQUIRED_FIELDS = {"venue_id", "title", "starts_at", "ends_at"}
OPTIONAL_FIELDS = {"description", "is_published"}


def parse_row(row):
    if None in row or any(value is None for value in row.values()):
        raise ValueError("число столбцов не совпадает с заголовком")
    title = row["title"].strip()
    if not title or len(title) > 200:
        raise ValueError("название должно содержать от 1 до 200 символов")
    venue_id = int(row["venue_id"])
    if not 1 <= venue_id <= 2**63 - 1:
        raise ValueError("некорректный venue_id")
    start, end = parse_datetime(row["starts_at"]), parse_datetime(row["ends_at"])
    if not start or not end or timezone.is_naive(start) or timezone.is_naive(end):
        raise ValueError("даты должны быть в ISO 8601 со смещением")
    if end <= start:
        raise ValueError("окончание должно быть позже начала")
    published = row.get("is_published", "false").strip().lower()
    if published not in {"true", "false"}:
        raise ValueError("is_published должен быть true или false")
    return Event(
        venue_id=venue_id, title=title, starts_at=start, ends_at=end,
        description=row.get("description", "").strip(), is_published=published == "true",
    )


def read_events(path):
    errors = []
    events = []
    seen = set()
    try:
        with open(path, newline="", encoding="utf-8-sig") as file:
            reader = csv.DictReader(file, strict=True)
            headers = reader.fieldnames or []
            if (not REQUIRED_FIELDS <= set(headers)
                or set(headers) - (REQUIRED_FIELDS | OPTIONAL_FIELDS)
                or len(set(headers)) != len(headers)):
                raise CommandError("CSV должен содержать venue_id, title, starts_at, ends_at.")
            for row in reader:
                try:
                    event = parse_row(row)
                    key = (event.venue_id, event.title, event.starts_at)
                    if key in seen:
                        raise ValueError("повтор мероприятия на той же площадке и в то же время")
                    seen.add(key)
                    events.append((reader.line_num, event))
                except ValueError as exc:
                    errors.append(f"Строка {reader.line_num}: {exc}")
    except (OSError, UnicodeError, csv.Error) as exc:
        raise CommandError(f"Ошибка чтения CSV: {exc}") from exc
    if errors:
        raise CommandError("\n".join(errors))
    if not events:
        raise CommandError("В CSV нет мероприятий.")
    return events


class Command(BaseCommand):
    help = "Пакетно импортировать мероприятия из CSV, проверив весь файл перед записью."

    def add_arguments(self, parser):
        parser.add_argument("path")

    def handle(self, *args, **options):
        rows = read_events(options["path"])
        venue_ids = {event.venue_id for _, event in rows}
        try:
            with transaction.atomic():
                venues = Venue.objects.in_bulk(venue_ids)
                seen = set(Event.objects.filter(
                    venue_id__in=venue_ids,
                    starts_at__in={event.starts_at for _, event in rows},
                ).values_list("venue_id", "title", "starts_at"))
                errors = []
                for line, event in rows:
                    if event.venue_id not in venues:
                        errors.append(f"Строка {line}: площадка {event.venue_id} не найдена")
                    if (event.venue_id, event.title, event.starts_at) in seen:
                        errors.append(f"Строка {line}: мероприятие уже существует")
                if errors:
                    raise CommandError("\n".join(errors))
                Event.objects.bulk_create([event for _, event in rows], batch_size=500)
        except IntegrityError as exc:
            constraint = getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None)
            raise CommandError(f"Импорт отменён. Конфликт данных: {constraint or 'целостность'}.") from exc
        self.stdout.write(f"Импортировано мероприятий: {len(rows)}.")
