BEGIN;

-- Новая сущность: покупатель и связанный с ним заказ.
INSERT INTO customers (email, first_name, last_name, registered_at)
VALUES ('lab2.dml@example.com', 'Сергей', 'Белов', TIMESTAMPTZ '2026-11-20 09:00:00+03')
ON CONFLICT (email) DO NOTHING;

INSERT INTO orders (customer_id, payment_reference, status, purchased_at)
SELECT customer_id, 'LAB2-DML-PAID', 'pending', TIMESTAMPTZ '2026-12-05 12:00:00+03'
FROM customers WHERE email = 'lab2.dml@example.com'
ON CONFLICT (payment_reference) DO NOTHING;

-- Существующий заказ переводится из ожидания оплаты в оплаченный.
UPDATE orders SET status = 'paid'
WHERE payment_reference = 'LAB2-DML-PAID' AND status = 'pending'
RETURNING order_id, payment_reference, status;

INSERT INTO tickets (ticket_code, order_id, event_id, category_id, price_at_purchase, issued_at)
SELECT 'LAB2-DML-TICKET', o.order_id, ett.event_id, ett.category_id, ett.price,
       o.purchased_at + INTERVAL '1 minute'
FROM orders o
JOIN events e ON e.title = 'Весенний джаз'
    AND e.starts_at = TIMESTAMPTZ '2027-03-10 19:00:00+03'
JOIN event_ticket_types ett ON ett.event_id = e.event_id
JOIN ticket_categories c ON c.category_id = ett.category_id AND c.name = 'Партер'
WHERE o.payment_reference = 'LAB2-DML-PAID' AND o.status = 'paid'
ON CONFLICT (ticket_code) DO NOTHING;

-- Массовое изменение: закрытие просроченных неоплаченных заказов
UPDATE orders o SET status = 'failed'
WHERE o.payment_reference LIKE 'LAB2-ORDER-%'
  AND o.status = 'pending'
  AND o.purchased_at < TIMESTAMPTZ '2026-12-01 00:00:00+03'
  AND NOT EXISTS (SELECT 1 FROM tickets t WHERE t.order_id = o.order_id)
RETURNING order_id, payment_reference, status;

-- Удаление тестового неуспешного заказа без билетов.
INSERT INTO orders (customer_id, payment_reference, status, purchased_at)
SELECT customer_id, 'LAB2-DML-DELETE', 'failed', TIMESTAMPTZ '2026-12-05 13:00:00+03'
FROM customers WHERE email = 'lab2.dml@example.com'
ON CONFLICT (payment_reference) DO NOTHING;

DELETE FROM orders o
WHERE o.payment_reference = 'LAB2-DML-DELETE'
  AND o.status = 'failed'
  AND NOT EXISTS (SELECT 1 FROM tickets t WHERE t.order_id = o.order_id)
RETURNING order_id, payment_reference;

COMMIT;

-- Демонстрация ROLLBACK
SELECT last_name FROM customers WHERE email = 'lab2.dml@example.com';
SELECT count(*) AS rollback_orders FROM orders WHERE payment_reference = 'LAB2-ROLLBACK';

BEGIN;
UPDATE customers SET last_name = 'Временная фамилия'
WHERE email = 'lab2.dml@example.com';

INSERT INTO orders (customer_id, payment_reference, status, purchased_at)
SELECT customer_id, 'LAB2-ROLLBACK', 'pending', TIMESTAMPTZ '2026-12-06 10:00:00+03'
FROM customers WHERE email = 'lab2.dml@example.com';

SELECT last_name FROM customers WHERE email = 'lab2.dml@example.com';
SELECT count(*) AS rollback_orders FROM orders WHERE payment_reference = 'LAB2-ROLLBACK';
ROLLBACK;

SELECT last_name FROM customers WHERE email = 'lab2.dml@example.com';
SELECT count(*) AS rollback_orders FROM orders WHERE payment_reference = 'LAB2-ROLLBACK';
