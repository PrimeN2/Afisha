WITH ticket_counts AS (
    SELECT i.offer_id,
           sum(i.quantity) FILTER (WHERE o.status = 'paid') AS sold,
           sum(i.quantity) FILTER (
                WHERE o.status = 'pending' AND o.expires_at > statement_timestamp()
           ) AS reserved,
           sum(i.quantity * i.unit_price) FILTER (WHERE o.status = 'paid') AS revenue
    FROM order_items i JOIN orders o USING (order_id)
    GROUP BY i.offer_id
), event_totals AS (
    SELECT f.event_id, sum(f.capacity) AS capacity,
           coalesce(sum(t.sold), 0)::bigint AS sold,
           coalesce(sum(t.reserved), 0)::bigint AS reserved,
           coalesce(sum(t.revenue), 0) AS revenue
    FROM event_ticket_types f LEFT JOIN ticket_counts t USING (offer_id)
    GROUP BY f.event_id
), ranked AS (
    SELECT e.event_id, e.title, v.venue_id, v.name AS venue, v.city,
           coalesce(m.capacity, 0) AS capacity, coalesce(m.sold, 0) AS sold,
           coalesce(m.reserved, 0) AS reserved,
           coalesce(m.capacity - m.sold - m.reserved, 0) AS available,
           round(100.0 * m.sold / nullif(m.capacity, 0), 2) AS sold_pct,
           coalesce(m.revenue, 0) AS revenue,
           dense_rank() OVER (PARTITION BY v.venue_id ORDER BY coalesce(m.revenue, 0) DESC) AS venue_rank
    FROM events e JOIN venues v USING (venue_id)
    LEFT JOIN event_totals m USING (event_id)
)
SELECT *
FROM ranked
WHERE (%(event_id)s::bigint IS NULL OR event_id = %(event_id)s)
ORDER BY venue_id, venue_rank, event_id
