BEGIN;

INSERT INTO venues (name, city, address) VALUES
    ('Клуб Север', 'Москва', 'ул. Лесная, 12'),
    ('Театр Маяк', 'Санкт-Петербург', 'Невский проспект, 84');

INSERT INTO events (venue_id, title, starts_at, ends_at)
SELECT venue_id, 'Космический джаз',
       TIMESTAMPTZ '2026-12-12 19:00:00+03',
       TIMESTAMPTZ '2026-12-12 22:00:00+03'
FROM venues
WHERE city = 'Москва' AND name = 'Клуб Север';

INSERT INTO events (venue_id, title, starts_at, ends_at)
SELECT venue_id, 'Ночь электроники',
       TIMESTAMPTZ '2027-01-16 21:00:00+03',
       TIMESTAMPTZ '2027-01-17 03:00:00+03'
FROM venues
WHERE city = 'Москва' AND name = 'Клуб Север';

INSERT INTO events (venue_id, title, starts_at, ends_at)
SELECT venue_id, 'Пьеса «Точка»',
       TIMESTAMPTZ '2027-02-20 18:30:00+03',
       TIMESTAMPTZ '2027-02-20 20:30:00+03'
FROM venues
WHERE city = 'Санкт-Петербург' AND name = 'Театр Маяк';

INSERT INTO ticket_categories (name, description) VALUES
    ('Партер', 'Основная категория мест'),
    ('VIP', 'Места повышенного комфорта'),
    ('Балкон', 'Места на балконе');

INSERT INTO event_ticket_types (event_id, category_id, price, capacity)
SELECT e.event_id, c.category_id, seed.price, seed.capacity
FROM (VALUES
    ('Космический джаз', 'Партер', 1800.00::numeric, 2),
    ('Космический джаз', 'VIP', 3500.00::numeric, 2),
    ('Ночь электроники', 'Партер', 2400.00::numeric, 50),
    ('Ночь электроники', 'VIP', 5000.00::numeric, 10),
    ('Пьеса «Точка»', 'Балкон', 1200.00::numeric, 20)
) AS seed(event_title, category_name, price, capacity)
JOIN events e ON e.title = seed.event_title
JOIN ticket_categories c ON c.name = seed.category_name;

INSERT INTO customers (email, first_name, last_name) VALUES
    ('anna.ivanova@example.com', 'Анна', 'Иванова'),
    ('petr.smirnov@example.com', 'Пётр', 'Смирнов'),
    ('maria.orlova@example.com', 'Мария', 'Орлова');

INSERT INTO orders (customer_id, payment_reference, status, purchased_at)
SELECT customer_id, 'PAY-2026-0001', 'paid', TIMESTAMPTZ '2026-10-01 10:15:00+03'
FROM customers WHERE email = 'anna.ivanova@example.com';

INSERT INTO orders (customer_id, payment_reference, status, purchased_at)
SELECT customer_id, 'PAY-2026-0002', 'paid', TIMESTAMPTZ '2026-10-02 12:30:00+03'
FROM customers WHERE email = 'petr.smirnov@example.com';

INSERT INTO orders (customer_id, payment_reference, status, purchased_at)
SELECT customer_id, 'PAY-2026-0003', 'paid', TIMESTAMPTZ '2026-10-03 14:45:00+03'
FROM customers WHERE email = 'maria.orlova@example.com';

INSERT INTO tickets (ticket_code, order_id, event_id, category_id, price_at_purchase)
SELECT 'TCK-2026-0001', o.order_id, e.event_id, c.category_id, 1800.00
FROM orders o
JOIN customers cu ON cu.customer_id = o.customer_id
JOIN events e ON e.title = 'Космический джаз'
JOIN ticket_categories c ON c.name = 'Партер'
WHERE cu.email = 'anna.ivanova@example.com';

INSERT INTO tickets (ticket_code, order_id, event_id, category_id, price_at_purchase)
SELECT 'TCK-2026-0002', o.order_id, e.event_id, c.category_id, 1800.00
FROM orders o
JOIN customers cu ON cu.customer_id = o.customer_id
JOIN events e ON e.title = 'Космический джаз'
JOIN ticket_categories c ON c.name = 'Партер'
WHERE cu.email = 'anna.ivanova@example.com';

INSERT INTO tickets (ticket_code, order_id, event_id, category_id, price_at_purchase)
SELECT 'TCK-2026-0003', o.order_id, e.event_id, c.category_id, 3500.00
FROM orders o
JOIN customers cu ON cu.customer_id = o.customer_id
JOIN events e ON e.title = 'Космический джаз'
JOIN ticket_categories c ON c.name = 'VIP'
WHERE cu.email = 'petr.smirnov@example.com';

INSERT INTO tickets (ticket_code, order_id, event_id, category_id, price_at_purchase)
SELECT 'TCK-2026-0004', o.order_id, e.event_id, c.category_id, 1200.00
FROM orders o
JOIN customers cu ON cu.customer_id = o.customer_id
JOIN events e ON e.title = 'Пьеса «Точка»'
JOIN ticket_categories c ON c.name = 'Балкон'
WHERE cu.email = 'maria.orlova@example.com';

COMMIT;
