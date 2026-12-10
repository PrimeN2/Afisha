# Одновременная бронь последнего билета

В режиме `READ COMMITTED` два клиента могут одновременно прочитать доступность 1. Если отвечать на запрос на основании этого чтения, каждый клиент запишет свою бронь и итоговое число занятых мест станет 2 при квоте 1.

Функция `reserve_order` получает блокировки строк мероприятий в порядке `event_id`, затем блокирует предложения через `FOR UPDATE` в порядке `offer_id`. При вставке позиции `check_item_stock` проверяет остаток после получения блокировки. Второе подключение ждёт, пока первое завершит транзакцию. Если первая бронь зафиксирована, повторная проверка отклоняет вторую бронь с SQLSTATE `P1001`. При откате первой транзакции второе подключение получит билет. Так результат зависит от того, какая операция первой зафиксировала бронь, а квота соблюдается при обоих порядках.

Оплата блокирует свой заказ и те же предложения перед проверкой срока. Это исключает ситуацию, когда другая транзакция займёт освободившееся по времени место одновременно с оплатой. Блокировка заказа также сериализует оплату, отмену и повтор запроса с ключом идемпотентности.

## Повторение в psql

После запуска Compose и наполнения откройте два терминала.

```sh
docker compose exec db psql -X -U afisha_owner -d afisha
```

Для эксперимента первый терминал создаёт предложение с квотой 1 и показывает идентификаторы двух покупателей.

```sql
WITH demo_event AS (
    INSERT INTO events (venue_id, title, starts_at, ends_at)
    SELECT venue_id, 'Проверка последнего места',
           now() + interval '2 days', now() + interval '2 days 2 hours'
    FROM venues ORDER BY venue_id LIMIT 1
    RETURNING event_id
)
INSERT INTO event_ticket_types (event_id, category_id, price, capacity)
SELECT event_id, category_id, 1500, 1
FROM demo_event CROSS JOIN ticket_categories
WHERE name = 'Партер'
RETURNING offer_id;

SELECT customer_id FROM customers ORDER BY customer_id LIMIT 2;
```

В обоих терминалах задайте `offer` равным полученному `offer_id`, а `buyer` — разным `customer_id`. Команды `\set` принадлежат psql, число подставляется после имени переменной.

```text
\set offer 123
\set buyer 10
\set VERBOSITY verbose
```

В каждом терминале начните транзакцию и прочитайте доступность. Оба увидят 1.

```sql
BEGIN ISOLATION LEVEL READ COMMITTED;
SELECT pg_backend_pid(), available_tickets(:offer);
```

Выполните следующий вызов в первом терминале, затем во втором.

```sql
SELECT reserve_order(:buyer, jsonb_build_array(jsonb_build_object('offer_id', :offer, 'quantity', 1)));
```

Первый терминал получит идентификатор заказа, второй будет ждать. Выполните `COMMIT` в первом. Во втором появится ошибка `P1001`, после которой выполните `ROLLBACK`. Проверка ниже должна вернуть один заказ и доступность 0.

```sql
SELECT count(*) AS orders, available_tickets(:offer) AS available
FROM order_items
WHERE offer_id = :offer;
```

В REST API этот конфликт возвращает HTTP 409 с кодом `insufficient_capacity`. При превышении времени ожидания блокировки приложение возвращает HTTP 409 с кодом `transaction_conflict`. Тест `test_parallel_connections_wait_then_recheck_last_ticket` проверяет двух разных участников по PID, подтверждает ожидание через `pg_blocking_pids` и сверяет итоговое число броней. Тест `test_payment_rolls_back_when_ticket_issue_fails` отдельно вызывает ошибку на втором билете и проверяет, что попытка успешной оплаты и оба билета откатились, а заказ остался в брони.
