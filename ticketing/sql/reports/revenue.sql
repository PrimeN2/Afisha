SELECT e.event_id, e.title, v.city, sum(i.quantity) AS sold_tickets,
       round(sum(i.quantity * i.unit_price), 2) AS revenue
FROM orders o
JOIN order_items i USING (order_id)
JOIN event_ticket_types f USING (offer_id)
JOIN events e USING (event_id)
JOIN venues v USING (venue_id)
WHERE o.status = 'paid'
  AND (%(event_id)s::bigint IS NULL OR e.event_id = %(event_id)s)
  AND (%(paid_from)s::timestamptz IS NULL OR o.paid_at >= %(paid_from)s)
  AND (%(paid_before)s::timestamptz IS NULL OR o.paid_at < %(paid_before)s)
GROUP BY e.event_id, e.title, v.city
HAVING sum(i.quantity * i.unit_price) >= %(min_revenue)s
ORDER BY revenue DESC, e.event_id
