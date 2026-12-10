import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from statistics import median

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from psycopg import sql

from ticketing.reports import SQL_DIR


TABLES = (
    "venues", "events", "ticket_categories", "event_ticket_types", "customers",
    "orders", "order_items", "payments", "tickets",
)
INDEXES = ("events_public_venue_start", "orders_customer_recent", "orders_paid_by_time")


def choose_cases(cursor):
    cursor.execute("""
        SELECT v.venue_id, percentile_disc(0.65) WITHIN GROUP (ORDER BY e.starts_at)
        FROM venues v JOIN events e USING (venue_id)
        WHERE v.name = 'Учебная площадка [bench:1]'
        GROUP BY v.venue_id
    """)
    selected_venue = cursor.fetchone()
    cursor.execute("SELECT customer_id FROM customers WHERE email = 'bench-buyer-1@example.test'")
    customer = cursor.fetchone()
    if not selected_venue or not customer:
        raise CommandError("Сначала загрузите набор bench в отдельную базу.")
    cursor.execute("""
        SELECT date_trunc('day', percentile_disc(0.70) WITHIN GROUP (ORDER BY paid_at))
        FROM orders WHERE status = 'paid'
    """)
    start = cursor.fetchone()[0]
    return {
        "afisha": ("""
            SELECT event_id, title, starts_at
            FROM events
            WHERE is_published AND venue_id = %s AND starts_at >= %s
            ORDER BY starts_at, event_id LIMIT 20
        """, selected_venue),
        "customer_orders": ("""
            SELECT order_id, reference, status, created_at
            FROM orders WHERE customer_id = %s
            ORDER BY created_at DESC, order_id DESC LIMIT 20
        """, customer),
        "daily_revenue": (
            (SQL_DIR / "revenue.sql").read_text(encoding="utf-8"),
            {
                "event_id": None, "paid_from": start, "paid_before": start + timedelta(days=1),
                "min_revenue": Decimal(0),
            },
        ),
    }


def explain(cursor, cases, repeats):
    results = {}
    for label, (query, params) in cases.items():
        plans = []
        for attempt in range(repeats + 1):
            cursor.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query, params)
            payload = cursor.fetchone()[0]
            plan = json.loads(payload)[0] if isinstance(payload, str) else payload[0]
            if attempt:
                plans.append(plan)
        results[label] = plans
    return results


def scan_nodes(node):
    if "Scan" in node["Node Type"]:
        suffix = node.get("Index Name") or node.get("Relation Name", "")
        yield f"{node['Node Type']} {suffix}".strip()
    for child in node.get("Plans", []):
        yield from scan_nodes(child)


def summary(counts, runs, server, repeats, sizes):
    lines = [
        "# Сравнение планов запросов",
        "",
        f"PostgreSQL {server}. В девяти предметных таблицах {sum(counts.values()):,} строк.".replace(",", " "),
        "",
        "Запрос «Афиша» выбирает ближайшие события одной площадки, «Заказы» — последние "
        "заказы покупателя с большой историей, «Выручка» — оплаченные продажи за одни сутки.",
        "",
        f"Каждый запрос выполнен {repeats} раз после одного прогрева. Сравниваются медианы "
        "времени выполнения и суммы обращений к общим буферам (hit + read). Базовый "
        "вариант сохраняет индексы ключей и внешних связей.",
        "",
        "| Запрос | До, мс | После, мс | Буферы до | Буферы после | Изменение плана |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for label in runs["before"]:
        old, new = runs["before"][label], runs["after"][label]
        old_ms = median(result["Execution Time"] for result in old)
        new_ms = median(result["Execution Time"] for result in new)
        buffers = [
            int(median(p["Plan"].get("Shared Hit Blocks", 0) + p["Plan"].get("Shared Read Blocks", 0)
                       for p in series))
            for series in (old, new)
        ]
        old_nodes = ", ".join(dict.fromkeys(scan_nodes(old[0]["Plan"])))
        new_nodes = ", ".join(dict.fromkeys(scan_nodes(new[0]["Plan"])))
        lines.append(
            f"| {label} | {old_ms:.3f} | {new_ms:.3f} | {buffers[0]} | {buffers[1]} | "
            f"{old_nodes} → {new_nodes} |"
        )
    lines.extend(["", "Размеры индексов на этом наборе", ""])
    lines.extend(f"- `{name}` — {size / 1024:.0f} КиБ." for name, size in sizes.items())
    lines.extend([
        "",
        "Вставка события или заказа поддерживает соответствующие индексы. Индекс по дате "
        "оплаты содержит только оплаченные заказы и обновляется при переходе в `paid`. "
        "Индексы используют дополнительное место и увеличивают объём работы при записи. "
        "Приведённые времена относятся к чтению при прогретом кэше на этом наборе.",
        "",
    ])
    return "\n".join(lines)


class Command(BaseCommand):
    help = "Сравнить планы на наборе bench и сохранить EXPLAIN (ANALYZE, BUFFERS)."

    def add_arguments(self, parser):
        parser.add_argument("--output", type=Path, default=Path("docs/benchmark"))
        parser.add_argument("--repeats", type=int, default=7)

    def handle(self, *args, **options):
        repeats = options["repeats"]
        if not 3 <= repeats <= 30:
            raise CommandError("--repeats должен быть от 3 до 30.")
        with transaction.atomic(), connection.cursor() as cursor:
            counts = {}
            for table in TABLES:
                cursor.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table)))
                counts[table] = cursor.fetchone()[0]
            if sum(counts.values()) < 100_000:
                raise CommandError("Для измерений нужно не менее 100 000 строк.")
            cases = choose_cases(cursor)
            cursor.execute("SHOW server_version")
            server = cursor.fetchone()[0]
            cursor.execute("ANALYZE events, orders, order_items, event_ticket_types")
            definitions = {}
            for index in INDEXES:
                cursor.execute("SELECT pg_get_indexdef(to_regclass(%s))", [index])
                definitions[index] = cursor.fetchone()[0]
                if definitions[index] is None:
                    raise CommandError("Сначала примените миграцию с индексами.")
                cursor.execute(sql.SQL("DROP INDEX {}").format(sql.Identifier(index)))
            before = explain(cursor, cases, repeats)
            for definition in definitions.values():
                cursor.execute(definition)
            after = explain(cursor, cases, repeats)
            sizes = {}
            for index in INDEXES:
                cursor.execute("SELECT pg_relation_size(to_regclass(%s))", [index])
                sizes[index] = cursor.fetchone()[0]
            transaction.set_rollback(True)
        output = options["output"]
        output.mkdir(parents=True, exist_ok=True)
        runs = {"before": before, "after": after}
        (output / "plans.json").write_text(json.dumps({
            "postgresql": server, "table_counts": counts, "index_bytes": sizes,
            "cases": {label: {"sql": query.strip(), "params": params}
                      for label, (query, params) in cases.items()}, **runs,
        }, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
        (output / "README.md").write_text(summary(counts, runs, server, repeats, sizes), encoding="utf-8")
        self.stdout.write(f"Результаты измерений сохранены в {output}.")
