SELECT e.event_id, e.title, v.city, e.starts_at
FROM events e JOIN venues v USING (venue_id)
WHERE e.is_published
  AND NOT EXISTS (
    SELECT 1
    FROM event_ticket_types f JOIN order_items i USING (offer_id) JOIN orders o USING (order_id)
    WHERE f.event_id = e.event_id AND o.status = 'paid'
  )
ORDER BY e.starts_at, e.event_id
