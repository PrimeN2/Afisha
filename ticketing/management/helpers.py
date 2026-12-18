from django.db import connection


def lock_command(cursor, name):
    cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [name])


def execute_counted_update(query):
    with connection.cursor() as cursor:
        cursor.execute(query)
        return cursor.rowcount
