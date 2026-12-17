from django.db import connection, transaction
from psycopg.types.json import Jsonb

from .models import Payment
from .queries import tickets_with_details


RESERVE_ORDER = "SELECT reserve_order(%s, %s)"
LOCK_TIMEOUT_SQL = "SET LOCAL lock_timeout = '3s'"


def reserve(customer_id, items):
    params = [customer_id, Jsonb(items)]
    return run_operation(RESERVE_ORDER, params)


def pay(customer_id, order_id, key, outcome):
    return run_operation("SELECT pay_order(%s, %s, %s, %s)", [customer_id, order_id, key, outcome])


def payment_result(customer_id, order_id, key, outcome):
    payment_id = pay(customer_id, order_id, key, outcome)
    payment = Payment.objects.get(pk=payment_id)
    tickets = tickets_with_details().filter(order_item__order_id=order_id)
    return {"payment": payment, "tickets": tickets if payment.is_successful else tickets.none()}


def cancel(customer_id, order_id):
    return run_operation("SELECT cancel_order(%s, %s)", [customer_id, order_id])


@transaction.atomic
def run_operation(query, params):
    with connection.cursor() as cursor:
        cursor.execute(LOCK_TIMEOUT_SQL)
        cursor.execute(query, params)
        return cursor.fetchone()[0]
