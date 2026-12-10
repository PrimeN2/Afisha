CREATE VIEW v_order_details AS
SELECT o.order_id, o.reference, o.status, o.created_at, o.paid_at,
       c.customer_id, c.email, coalesce(i.quantity, 0) AS ordered_tickets,
       coalesce(i.total, 0) AS total
FROM orders o
JOIN customers c USING (customer_id)
LEFT JOIN (
    SELECT order_id, sum(quantity) AS quantity, sum(quantity * unit_price) AS total
    FROM order_items GROUP BY order_id
) i USING (order_id);

CREATE VIEW v_event_availability AS
SELECT e.event_id, e.title, v.city, e.starts_at, e.is_published,
       f.offer_id, c.category_id, c.name AS category, f.price, f.capacity,
       available_tickets(f.offer_id) AS available
FROM event_ticket_types f
JOIN events e USING (event_id)
JOIN venues v USING (venue_id)
JOIN ticket_categories c USING (category_id);

CREATE MATERIALIZED VIEW mv_monthly_sales AS
SELECT date_trunc('month', o.paid_at AT TIME ZONE 'Europe/Moscow')::date AS sales_month,
       c.category_id, c.name AS category, count(DISTINCT o.order_id) AS paid_orders,
       count(t.ticket_id) AS sold_tickets, sum(i.unit_price) AS revenue
FROM orders o
JOIN order_items i USING (order_id)
JOIN tickets t ON t.order_item_id = i.id
JOIN event_ticket_types f USING (offer_id)
JOIN ticket_categories c USING (category_id)
WHERE o.status = 'paid'
GROUP BY 1, c.category_id, c.name;

CREATE UNIQUE INDEX monthly_sales_month_category ON mv_monthly_sales (sales_month, category_id);
