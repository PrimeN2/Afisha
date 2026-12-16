from django.db import connection, transaction
from psycopg.types.json import Jsonb


RESERVE_ORDER = "SELECT reserve_order(%s, %s)"
LOCK_TIMEOUT_SQL = "SET LOCAL lock_timeout = '3s'"


def reserve(customer_id, items):
    params = [customer_id, Jsonb(items)]
    return run_operation(RESERVE_ORDER, params)


def pay(customer_id, order_id, key, outcome):
    return run_operation("SELECT pay_order(%s, %s, %s, %s)", [customer_id, order_id, key, outcome])


def cancel(customer_id, order_id):
    return run_operation("SELECT cancel_order(%s, %s)", [customer_id, order_id])


@transaction.atomic
def run_operation(query, params):
    with connection.cursor() as cursor:
        cursor.execute(LOCK_TIMEOUT_SQL)
        cursor.execute(query, params)
        return cursor.fetchone()[0]
