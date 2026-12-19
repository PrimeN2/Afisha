# Шпаргалка для защиты «Афиши»

В Swagger показывают поведение REST API. Через `psql` можно показать таблицы, ограничения, SQL, транзакции и аудит. Команды `manage.py` нужны для подготовки данных и проверки проекта. Все команды терминала ниже выполняются в каталоге проекта.

## Подготовка

```bash
docker compose ps
```

Для показа нужны запущенные сервисы `db` и `web`. Одноразовый сервис `migrate` применяет миграции и настраивает права, после чего завершается. Если проект остановлен, запусти его командой `docker compose up -d --build`. На этой машине Swagger открыт на [порту 18090](http://127.0.0.1:18090/api/docs/). Порт задаётся в `.env`.

На новой копии проекта сначала выполни `python3 scripts/make_env.py`, затем запусти Compose и один раз заполни базу командой `docker compose run --rm migrate python manage.py seed_data`.

Если нужен готовый заказ в состоянии `pending`, прямо перед показом запусти:

```bash
docker compose run --rm migrate python manage.py demo_hold
```

Команда выведет ID заказа, `customer_id` и время истечения. Для отчётов в Swagger нужен администратор. Его можно создать командой `docker compose run --rm migrate python manage.py createsuperuser`.

## Подключение напрямую к PostgreSQL

```bash
docker compose exec db psql -X -U afisha_owner -d afisha
```

Откроется консоль `psql` с приглашением `afisha=>`. Дальше команды этого раздела вводятся в ней. У команд `psql` с обратной косой чертой точка с запятой не нужна. SQL-запросы заканчиваются точкой с запятой.

| Команда в psql | Что показывает |
| --- | --- |
| `\conninfo` | К какой БД и под какой ролью открыто подключение. |
| `\pset pager off` | Выводит результаты прямо в терминал. Удобно при показе. |
| `\dt`, `\dv`, `\dm` | Таблицы, представления и материализованные представления. |
| `\d+ event_ticket_types` | Столбцы, индексы, ограничения и триггеры предложений. |
| `\d+ orders`, `\d+ order_items` | Структуру заказа и его позиций. |
| `\sf reserve_order(bigint,jsonb)` | Исходный код функции бронирования. |
| `\sf pay_order(bigint,bigint,text,text)` | Исходный код функции оплаты. |
| `\q` | Выход из psql обратно в терминал. |

### Запросы для показа

Площадки и мероприятия связываются через `venue_id`. Вариант этого запроса легко поменять на защите, например добавить `WHERE v.city = 'Москва'` перед сортировкой.

```sql
SELECT e.event_id, e.title, v.name AS venue, v.city, e.starts_at
FROM events e JOIN venues v USING (venue_id)
ORDER BY e.starts_at DESC, e.event_id
LIMIT 10;
```

Показать актуальные остатки и последний демонстрационный заказ. До окончания брони будет `pending` и один свободный билет из двух. После истечения будет `expired` и два свободных билета.

```sql
SELECT event_id, offer_id, title, capacity, available
FROM v_event_availability
WHERE title = 'Демонстрация активной брони'
ORDER BY event_id DESC, offer_id;

SELECT order_id, status, ordered_tickets, total
FROM v_order_details
WHERE email = 'demo-hold@example.test'
ORDER BY order_id DESC LIMIT 1;
```

Выручка мероприятий на основе оплаченных позиций. Измени число в `HAVING`, если попросят показать отчёт с другим порогом.

```sql
SELECT e.event_id, e.title, sum(i.quantity) AS sold,
       sum(i.quantity * i.unit_price) AS revenue
FROM orders o
JOIN order_items i USING (order_id)
JOIN event_ticket_types f USING (offer_id)
JOIN events e USING (event_id)
WHERE o.status = 'paid'
GROUP BY e.event_id, e.title
HAVING sum(i.quantity * i.unit_price) >= 3000
ORDER BY revenue DESC, e.event_id
LIMIT 10;
```

Если попросят открыть план запроса, выполни в `psql`:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT event_id, title, starts_at
FROM events
WHERE is_published AND venue_id = (SELECT min(venue_id) FROM venues)
ORDER BY starts_at, event_id
LIMIT 20;
```

Этот запрос покажет текущий план, фактическое время и обращения к буферам. На маленькой базе план может отличаться. Для сравнения до и после индексов открой [замеры на 130 785 строках](benchmark/README.md).

## Бронь и оплата напрямую через SQL

Выйди из интерактивного `psql` и выполни из терминала:

```bash
docker compose exec -T db psql -X -U afisha_owner -d afisha -f - < db/defense.sql
```

Скрипт создаёт отдельные данные внутри одной транзакции. Он бронирует два билета по 1 500 ₽, меняет текущую цену на 1 800 ₽, записывает отказ и проводит успешную оплату на 3 000 ₽ по цене брони. Повтор с тем же ключом возвращает тот же ID платежа. Скрипт показывает коды двух билетов и переходы цены и статуса в аудите, выполняет отложенные проверки целостности и откатывает демонстрацию. В конце `orders_after_rollback` и `events_after_rollback` равны нулю.

Если преподаватель хочет выполнять запросы по одному, открой [SQL-сценарий](../db/defense.sql) и вводи блоки по порядку в интерактивном `psql`. Команда `\gset demo_` выполняет предыдущий SQL и сохраняет полученный идентификатор в переменную с префиксом `demo_`. Например, `:demo_order_id` подставляет ID заказа.

## Конкурентный доступ и откат при ошибке

Параллельную бронь можно показать в двух терминалах по [инструкции](concurrency.md). Оба подключения видят последний доступный билет. Первое удерживает блокировку строки предложения, второе ждёт. После фиксации первой брони второе получает `P1001`. При ошибке второй транзакции выполни в её консоли `ROLLBACK;`.

Если времени на два терминала мало, покажи те же сценарии отдельными тестами:

```bash
docker compose run --rm migrate python manage.py test ticketing.tests.test_checkout.CheckoutTests.test_parallel_connections_wait_then_recheck_last_ticket -v 2
docker compose run --rm migrate python manage.py test ticketing.tests.test_checkout.CheckoutTests.test_payment_rolls_back_when_ticket_issue_fails -v 2
```

Первый тест проверяет, что подключения действительно разные и второе реально ждёт. Второй вызывает ошибку во время выдачи билетов и проверяет, что успешный платёж и билеты отсутствуют, а заказ остался в `pending`. Управляемый отказ `decline` в учебной оплате сохраняется как корректная попытка.

## Docker и Django

| Команда в терминале | Когда нужна |
| --- | --- |
| `docker compose logs --tail=50 web db` | Посмотреть ошибки веб-приложения или PostgreSQL. |
| `docker compose run --rm migrate python manage.py showmigrations ticketing` | Показать список миграций и какие из них применены. |
| `docker compose run --rm migrate python manage.py verify_legacy_migration` | Проверить перенос 40 заказов и 53 билетов с сохранением выручки. |
| `docker compose run --rm migrate python manage.py test` | Прогнать все проверки на отдельной тестовой БД. |
| `docker compose run --rm migrate python manage.py refresh_reports` | Обновить снимок помесячных продаж. |
| `docker compose run --rm migrate python manage.py expire_holds` | Сохранить статус просроченных заказов в таблице и зафиксировать переход в аудите. |

Если спросят, какой SQL генерирует Django или через какую роль работает веб, открой Python-консоль внутри контейнера:

```bash
docker compose exec web python manage.py shell
```

```python
from django.db import connection
from ticketing.models import Event

with connection.cursor() as cursor:
    cursor.execute("SELECT current_user")
    print(cursor.fetchone()[0])

query = Event.objects.select_related("venue").filter(is_published=True).order_by("starts_at")[:5]
print(query.query)
```

Ожидаемая роль веба — `afisha_app`. Для выхода из Python введи `exit()`.

## Что стоит уметь объяснить

- **Где хранятся цены.** `event_ticket_types.price` — текущая цена, `order_items.unit_price` — цена, зафиксированная при бронировании. Оплата использует сумму позиций заказа.
- **Какие записи меняет оплата.** Сохраняет попытку в `payments`, при успехе выдаёт билеты в `tickets` и меняет статус в `orders`. Триггер пишет изменение заказа в `audit_log`.
- **Почему хватает мест.** При бронировании PostgreSQL блокирует предложение и повторно считает продажи и активные брони под блокировкой. После освобождения блокировки следующий покупатель получает актуальный остаток.
- **Почему отчёты обновляются по-разному.** Обычное представление пересчитывает запрос при чтении. `mv_monthly_sales` хранит снимок, его обновляет `refresh_reports`.
- **Что сделали индексы.** Для афиши площадки и истории покупателя индекс даёт строки сразу в нужном порядке. Частичный индекс по `paid_at` помогает отобрать оплаченные заказы по времени. Сравнение времени, буферов и планов собрано в [результатах замеров](benchmark/README.md).

Для короткого показа достаточно трёх действий. Открой `psql` и покажи структуру `event_ticket_types`. Запусти `db/defense.sql` и объясни цену, оплату и откат. Затем покажи двух покупателей на последнее место вручную или через тест.
