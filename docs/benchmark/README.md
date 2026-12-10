# Сравнение планов запросов

PostgreSQL 17.11 (Homebrew). В девяти предметных таблицах 130 785 строк.

Запрос «Афиша» выбирает ближайшие события одной площадки, «Заказы» — последние заказы покупателя с большой историей, «Выручка» — оплаченные продажи за одни сутки.

Каждый запрос выполнен 7 раз после одного прогрева. Сравниваются медианы времени выполнения и суммы обращений к общим буферам (hit + read). Базовый вариант сохраняет индексы ключей и внешних связей.

| Запрос | До, мс | После, мс | Буферы до | Буферы после | Изменение плана |
| --- | ---: | ---: | ---: | ---: | --- |
| afisha | 0.068 | 0.010 | 89 | 23 | Bitmap Heap Scan events, Bitmap Index Scan events_venue_id_58abb90c → Index Scan events_public_venue_start |
| customer_orders | 0.514 | 0.009 | 328 | 22 | Bitmap Heap Scan orders, Bitmap Index Scan orders_customer_id_b7016332 → Index Scan orders_customer_recent |
| daily_revenue | 2.134 | 0.336 | 1271 | 866 | Seq Scan orders, Index Scan order_items_order_id_412ad78b, Index Scan event_ticket_types_pkey, Index Scan events_pkey, Index Scan venues_pkey → Bitmap Heap Scan orders, Bitmap Index Scan orders_paid_by_time, Index Scan order_items_order_id_412ad78b, Index Scan event_ticket_types_pkey, Index Scan events_pkey, Index Scan venues_pkey |

Размеры индексов на этом наборе

- `events_public_venue_start` — 240 КиБ.
- `orders_customer_recent` — 1200 КиБ.
- `orders_paid_by_time` — 280 КиБ.

Вставка события или заказа поддерживает соответствующие индексы. Индекс по дате оплаты содержит только оплаченные заказы и обновляется при переходе в `paid`. Индексы используют дополнительное место и увеличивают объём работы при записи. Приведённые времена относятся к чтению при прогретом кэше на этом наборе.
