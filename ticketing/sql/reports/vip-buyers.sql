SELECT c.customer_id, c.email, c.first_name, c.last_name
FROM customers c
WHERE EXISTS (
    SELECT 1 FROM orders o
    JOIN order_items i USING (order_id)
    JOIN event_ticket_types f USING (offer_id)
    JOIN ticket_categories tc USING (category_id)
    WHERE o.customer_id = c.customer_id AND o.status = 'paid' AND tc.name = 'VIP'
)
ORDER BY c.customer_id
