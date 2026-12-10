SELECT event_id, title, city, starts_at, offer_id, category, price, capacity, available
FROM v_event_availability
WHERE (%(event_id)s::bigint IS NULL OR event_id = %(event_id)s)
ORDER BY starts_at, event_id, offer_id
