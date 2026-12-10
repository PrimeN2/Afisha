from django.db import migrations


ORDER_DETAILS = """
CREATE OR REPLACE VIEW v_order_details AS
SELECT o.order_id, o.reference, {status} AS status, o.created_at, o.paid_at,
       c.customer_id, c.email, coalesce(i.quantity, 0) AS ordered_tickets,
       coalesce(i.total, 0) AS total
FROM orders o
JOIN customers c USING (customer_id)
LEFT JOIN (
    SELECT order_id, sum(quantity) AS quantity, sum(quantity * unit_price) AS total
    FROM order_items GROUP BY order_id
) i USING (order_id)
"""


class Migration(migrations.Migration):
    dependencies = [("ticketing", "0006_workload_indexes")]

    operations = [
        migrations.RunSQL(
            sql=[
                """
                CREATE FUNCTION effective_order_status(p_status varchar, p_expires_at timestamptz)
                RETURNS varchar
                LANGUAGE sql STABLE
                AS $$
                    SELECT CASE
                        WHEN p_status = 'pending' AND p_expires_at <= statement_timestamp()
                            THEN 'expired'
                        ELSE p_status
                    END
                $$
                """,
                ORDER_DETAILS.format(
                    status="effective_order_status(o.status, o.expires_at)::varchar(12)"
                ),
            ],
            reverse_sql=[
                ORDER_DETAILS.format(status="o.status"),
                "DROP FUNCTION effective_order_status(varchar, timestamptz)",
            ],
        ),
    ]
