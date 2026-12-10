-- seed_parameters is populated with bound parameters by the command.
INSERT INTO venues (city, name, address)
SELECT (ARRAY['Москва', 'Санкт-Петербург', 'Казань'])[1 + n % 3],
       format('Учебная площадка [%s:%s]', p.label, n),
       format('Театральная улица, %s', n)
FROM seed_parameters p CROSS JOIN generate_series(1, 18) AS series(n);

INSERT INTO ticket_categories (name, description) VALUES
    ('Партер', 'Места перед сценой'),
    ('Балкон', 'Места на балконе'),
    ('VIP', 'Места повышенной комфортности')
ON CONFLICT (name) DO NOTHING;

CREATE TEMP TABLE seed_venues ON COMMIT DROP AS
SELECT venue_id, city, row_number() OVER (ORDER BY venue_id) AS ordinal
FROM venues v CROSS JOIN seed_parameters p
WHERE v.name LIKE format('Учебная площадка [%s:%%]', p.label);

INSERT INTO events (venue_id, title, starts_at, ends_at, is_published)
SELECT v.venue_id, format('%s [%s:%s]',
       (ARRAY['Джазовый вечер', 'Камерный концерт', 'Премьера спектакля',
              'Выставка фотографии', 'Лекция о кино'])[1 + n % 5], p.label, n),
       dates.starts_at, dates.starts_at + interval '2 hours', n % 19 <> 0
FROM seed_parameters p
CROSS JOIN generate_series(1, greatest(90, p.order_count / 5)) AS series(n)
JOIN seed_venues v ON v.ordinal = 1 + n % 18
CROSS JOIN LATERAL (
    SELECT date_trunc('day', p.as_of)
           + CASE
                 WHEN p.label = 'demo' AND n % 3 = 0 THEN 1 + n % 30
                 ELSE n % 540 - 270
             END * interval '1 day'
           + (14 + n % 8) * interval '1 hour' AS starts_at
) dates
ORDER BY n;

INSERT INTO event_ticket_types (event_id, category_id, price, capacity)
SELECT e.event_id, c.category_id, 700 + 150 * (e.event_id % 11) + 600 * (c.name = 'VIP')::int,
       100 + 20 * (e.event_id % 5)
FROM events e CROSS JOIN seed_parameters p
JOIN ticket_categories c ON c.name IN ('Партер', 'VIP')
WHERE e.title LIKE format('%% [%s:%%]', p.label)
ORDER BY e.event_id, c.category_id;

CREATE TEMP TABLE seed_offers ON COMMIT DROP AS
SELECT f.offer_id, f.price, e.starts_at, row_number() OVER (ORDER BY f.offer_id) AS ordinal
FROM event_ticket_types f JOIN events e USING (event_id) CROSS JOIN seed_parameters p
WHERE e.title LIKE format('%% [%s:%%]', p.label);

INSERT INTO customers (email, first_name, last_name, registered_at)
SELECT format('%s-buyer-%s@example.test', p.label, n),
       (ARRAY['Анна', 'Мария', 'Артём', 'Иван', 'Ольга', 'Илья'])[1 + n % 6],
       (ARRAY['Петрова', 'Соколова', 'Волков', 'Смирнов', 'Орлова', 'Морозов'])[1 + n % 6],
       p.as_of - interval '600 days'
FROM seed_parameters p CROSS JOIN generate_series(1, greatest(30, p.order_count / 15)) AS series(n)
ORDER BY n;

CREATE TEMP TABLE seed_customers ON COMMIT DROP AS
SELECT customer_id, row_number() OVER (ORDER BY customer_id) AS ordinal
FROM customers c CROSS JOIN seed_parameters p
WHERE c.email LIKE format('%s-buyer-%%@example.test', p.label);

CREATE TEMP TABLE seed_orders ON COMMIT DROP AS
WITH basket AS (
    SELECT p.*, n, f.offer_id, f.starts_at,
           CASE n % 10
               WHEN 0 THEN 'expired'
               WHEN 1 THEN 'cancelled'
               WHEN 2 THEN CASE WHEN f.starts_at > p.as_of THEN 'pending' ELSE 'expired' END
               ELSE 'paid'
           END AS order_status,
           1 + (n % 3 = 0)::int AS quantity,
           f.price - CASE WHEN n % 8 = 0 THEN 100 ELSE 0 END AS unit_price
    FROM seed_parameters p CROSS JOIN generate_series(1, p.order_count) AS series(n)
    JOIN seed_offers f ON f.ordinal = 1 + n::bigint * 7919 % (SELECT count(*) FROM seed_offers)
)
SELECT format('%s-%s', label, basket.n) AS reference, c.customer_id, offer_id, order_status,
       quantity, unit_price, basket.n % 17 = 0 AS has_decline,
       CASE WHEN order_status = 'pending' THEN as_of - interval '3 minutes'
            ELSE least(as_of - (1 + basket.n % 120) * interval '1 day',
                       starts_at - (2 + basket.n % 30) * interval '1 day')
                 - (basket.n % 1440) * interval '1 minute'
       END AS created_at
FROM basket
JOIN seed_customers c
    ON c.ordinal = CASE WHEN basket.n % 13 = 0 THEN 1
                  ELSE 1 + basket.n::bigint * 719 % (SELECT count(*) FROM seed_customers) END;

INSERT INTO orders (reference, customer_id, status, created_at, expires_at, paid_at)
SELECT reference, customer_id, order_status, created_at, created_at + interval '15 minutes',
       CASE WHEN order_status = 'paid' THEN created_at + interval '2 minutes' END
FROM seed_orders ORDER BY reference;

INSERT INTO order_items (order_id, offer_id, quantity, unit_price)
SELECT o.order_id, s.offer_id, s.quantity, s.unit_price
FROM seed_orders s JOIN orders o USING (reference)
ORDER BY s.offer_id, o.order_id;

INSERT INTO payments (order_id, idempotency_key, outcome, amount, created_at)
SELECT o.order_id, 'seed-success', 'success', s.quantity * s.unit_price, o.paid_at
FROM seed_orders s JOIN orders o USING (reference)
WHERE o.status = 'paid'
UNION ALL
SELECT o.order_id, 'seed-decline', 'decline', s.quantity * s.unit_price,
       o.created_at + interval '1 minute'
FROM seed_orders s JOIN orders o USING (reference)
WHERE s.has_decline;

INSERT INTO tickets (ticket_code, order_item_id, issued_at)
SELECT format('seed-%s-%s', o.reference, series.n), i.id, o.paid_at
FROM seed_orders s JOIN orders o USING (reference)
JOIN order_items i USING (order_id)
CROSS JOIN LATERAL generate_series(1, i.quantity) AS series(n)
WHERE o.status = 'paid';

-- A small unsold event makes the defense scenario independent of seed orders.
WITH demo_event AS (
    INSERT INTO events (venue_id, title, starts_at, ends_at, is_published)
    SELECT v.venue_id, 'Демонстрационный концерт', as_of + interval '7 days',
           as_of + interval '7 days 2 hours', true
    FROM seed_parameters CROSS JOIN seed_venues v
    WHERE label = 'demo' AND v.ordinal = 1
    RETURNING event_id
)
INSERT INTO event_ticket_types (event_id, category_id, price, capacity)
SELECT event_id, category_id, 1500, 2
FROM demo_event CROSS JOIN ticket_categories
WHERE name = 'Партер';
