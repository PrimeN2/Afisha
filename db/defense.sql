\set ON_ERROR_STOP on
\pset pager off

BEGIN;

INSERT INTO venues (name, city, address)
VALUES ('SQL-показ ' || gen_random_uuid()::text, 'Москва', 'Учебная улица, 1')
RETURNING venue_id
\gset demo_

INSERT INTO ticket_categories (name)
VALUES ('SQL-показ ' || gen_random_uuid()::text)
RETURNING category_id
\gset demo_

INSERT INTO events (venue_id, title, starts_at, ends_at, is_published)
VALUES (:demo_venue_id, 'Бронирование через SQL', now() + interval '7 days',
        now() + interval '7 days 2 hours', true)
RETURNING event_id
\gset demo_

INSERT INTO event_ticket_types (event_id, category_id, price, capacity)
VALUES (:demo_event_id, :demo_category_id, 1500, 2)
RETURNING offer_id
\gset demo_

INSERT INTO customers (email, first_name, last_name)
VALUES (format('defense-%s@example.test', gen_random_uuid()), 'Анна', 'Учебная')
RETURNING customer_id
\gset demo_

\echo '1. Бронируем два билета в PostgreSQL'
SELECT reserve_order(:demo_customer_id, jsonb_build_array(
    jsonb_build_object('offer_id', :demo_offer_id, 'quantity', 2)
)) AS order_id
\gset demo_

SELECT order_id, status, total, available_tickets(:demo_offer_id) AS available
FROM v_order_details WHERE order_id = :demo_order_id;

\echo '2. Повышаем цену предложения и сохраняем отклонённую попытку'
UPDATE event_ticket_types SET price = 1800 WHERE offer_id = :demo_offer_id;
SELECT pay_order(:demo_customer_id, :demo_order_id, 'defense-decline', 'decline') AS attempt_id;
SELECT order_id, status, total FROM v_order_details WHERE order_id = :demo_order_id;

\echo '3. Оплачиваем по сохранённой цене'
SELECT pay_order(:demo_customer_id, :demo_order_id, 'defense-success', 'success') AS payment_id
\gset demo_

SELECT order_id, status, total FROM v_order_details WHERE order_id = :demo_order_id;
SELECT id, outcome, amount FROM payments WHERE order_id = :demo_order_id ORDER BY id;
SELECT t.ticket_code, i.unit_price AS price_at_booking, f.price AS current_price
FROM tickets t
JOIN order_items i ON i.id = t.order_item_id
JOIN event_ticket_types f USING (offer_id)
WHERE i.order_id = :demo_order_id ORDER BY t.ticket_id;

\echo '4. Повторяем успешный запрос с тем же ключом'
SELECT pay_order(:demo_customer_id, :demo_order_id, 'defense-success', 'success') AS repeat_id,
       :demo_payment_id AS original_id;

\echo '5. Показываем смену цены и статуса в аудите'
SELECT entity, operation, changed_at,
       coalesce(old_data->>'status', old_data->>'price') AS before,
       coalesce(new_data->>'status', new_data->>'price') AS after
FROM audit_log
WHERE operation = 'UPDATE' AND (
    (entity = 'orders' AND record_id = :demo_order_id)
    OR (entity = 'event_ticket_types' AND record_id = :demo_offer_id)
)
ORDER BY id;

\echo '6. Выполняем отложенные проверки целостности и откатываем показ'
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;

SELECT (SELECT count(*) FROM orders WHERE order_id = :demo_order_id) AS orders_after_rollback,
       (SELECT count(*) FROM events WHERE event_id = :demo_event_id) AS events_after_rollback;
