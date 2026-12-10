WITH paid_totals AS (
    SELECT o.order_id, date_trunc('month', o.paid_at AT TIME ZONE 'Europe/Moscow') AS month,
           sum(i.quantity) AS tickets, sum(i.quantity * i.unit_price) AS revenue
    FROM orders o JOIN order_items i USING (order_id)
    WHERE o.status = 'paid'
      AND (%(paid_from)s::timestamptz IS NULL OR o.paid_at >= %(paid_from)s)
      AND (%(paid_before)s::timestamptz IS NULL OR o.paid_at < %(paid_before)s)
    GROUP BY o.order_id
), monthly AS (
    SELECT month, count(*) AS orders, sum(tickets) AS tickets, sum(revenue) AS revenue
    FROM paid_totals GROUP BY month
), calendar AS (
    SELECT generate_series(min(month), max(month), interval '1 month') AS month
    FROM monthly
), series AS (
    SELECT c.month, coalesce(m.orders, 0) AS paid_orders,
           coalesce(m.tickets, 0)::bigint AS sold_tickets, coalesce(m.revenue, 0) AS revenue
    FROM calendar c LEFT JOIN monthly m USING (month)
)
SELECT month::date AS sales_month, paid_orders, sold_tickets, revenue,
       revenue - lag(revenue) OVER (ORDER BY month) AS change_from_previous_month,
       sum(revenue) OVER (ORDER BY month) AS cumulative_revenue
FROM series
ORDER BY month
