# RestoFlow — логическая ERD PostgreSQL

Целевая модель для согласования с преподавателем. Таблицы ниже задают поля, типы, ключи и ограничения. [ТЗ](../TZ.md) · [Статусы](../order-states.md) · [Транзакции](transactions.md)

| Диаграмма | SVG | Редактируемый исходник |
|---|---|---|
| Общая ERD, включая техническую таблицу сессий Django | [Открыть в полном размере](erd.svg) | [Mermaid](erd.mmd) |
| Справочники и доступ | [SVG](erd-reference.svg) | [Mermaid](erd-reference.mmd) |
| Заказ и кухня | [SVG](erd-orders.svg) | [Mermaid](erd-orders.mmd) |
| Финансы, аудит и повторы запросов | [SVG](erd-finance.svg) | [Mermaid](erd-finance.mmd) |

На предметных схемах таблицы соседних областей показаны по имени. Их поля доступны в общей ERD и в соответствующей предметной схеме.

## Обозначения

Сплошная линия означает, что весь внешний ключ входит в первичный ключ дочерней записи. Пунктирная линия обозначает остальные связи. Маркеры на концах показывают обязательность и кратность. В Mermaid `PK` обозначает первичный ключ, `FK` — внешний, `UK` — уникальный. В таблицах этого документа `UQ` соответствует `UK`. Комментарий `UK(...)` объединяет поля одного составного ограничения. Частичный уникальный индекс `SALES_ORDER.table_id` показан комментарием с условием. Перечни полей составных PK и FK и условия проверок приведены ниже.

Поля обязательны (`NOT NULL`), где явно не указано `NULL`. `UQ` — уникальность, `CK` — проверка. Глобальные `id` — `bigint` с генерацией БД. Номера гостей, строк, порций и партий — `integer > 0`, локальны для заказа, выдаются под его блокировкой и не переиспользуются. Составные FK используют перечисленный порядок столбцов. Время — `timestamptz`, деньги — `bigint` в копейках, процент скидки — `integer` в базисных пунктах. Указанные ограничения FK запрещают удаление связанных записей. Архивирование сохраняет идентификаторы.

## Справочники и доступ

| Сущность и назначение | Поля PostgreSQL | Ограничения |
|---|---|---|
| `EMPLOYEE` — учётная запись сотрудника Django | `id bigint PK`, `username varchar(150)`, `display_name varchar(150)`, `password varchar(128)`, `role varchar(16)`, `is_active boolean`, `created_at timestamptz` | UQ `username`. `password` хранит хеш Django. CK роли `WAITER`, `CASHIER`, `COOK`, `ADMIN`. Деактивация вместо удаления. |
| `DINING_TABLE` — стол основного зала | `id bigint PK`, `label varchar(50)`, `archived_at timestamptz NULL` | UQ `label` среди всех столов. Архивирование только без открытого заказа. |
| `MENU_CATEGORY` — категория | `id bigint PK`, `name varchar(100)`, `sort_order integer`, `archived_at timestamptz NULL` | UQ `name`. CK `sort_order ≥ 0`. Активные блюда перед архивированием переносятся или архивируются. |
| `MENU_ITEM` — блюдо | `id bigint PK`, `category_id bigint FK → MENU_CATEGORY`, `name varchar(160)`, `price_minor bigint`, `is_available boolean`, `archived_at timestamptz NULL` | UQ `(category_id, name)`. CK `price_minor ≥ 0`. Стоп-лист — `is_available = false`. |
| `ITEM_MODIFIER_GROUP` — группа выбора конкретного блюда | `id bigint PK`, `item_id bigint FK → MENU_ITEM`, `name varchar(100)`, `min_choices smallint`, `max_choices smallint`, `archived_at timestamptz NULL` | UQ `(item_id, name)`. CK `0 ≤ min_choices ≤ max_choices`, для активной группы сервис проверяет достаточное число активных вариантов. |
| `ITEM_MODIFIER` — вариант группы | `id bigint PK`, `group_id bigint FK → ITEM_MODIFIER_GROUP`, `name varchar(100)`, `extra_minor bigint`, `archived_at timestamptz NULL` | UQ `(group_id, name)`. CK `extra_minor ≥ 0`. Один вариант можно выбрать в позиции один раз. |
| `COURSE` — курс подачи | `id bigint PK`, `name varchar(80)`, `sort_order integer`, `archived_at timestamptz NULL` | UQ `name`. CK `sort_order ≥ 0`. При одинаковом порядке сортировка по `id`. |

Для сессий Django с хранением в БД предусмотрена инфраструктурная `django_session`: `session_key varchar(40) PK`, `session_data text`, `expire_date timestamptz` с индексом. Связь с учётной записью управляется Django. Служебные таблицы фреймворка не участвуют в предметных расчётах.

## Заказ и кухня

| Сущность и назначение | Поля PostgreSQL | Ограничения |
|---|---|---|
| `SALES_ORDER` — заказ, `id` используется как его номер | `id bigint PK`, `channel varchar(12)`, `table_id bigint NULL FK → DINING_TABLE`, `responsible_id bigint NULL FK → EMPLOYEE`, `created_by_id bigint FK → EMPLOYEE`, `state varchar(12)`, `discount_bp integer DEFAULT 0`, `version bigint DEFAULT 1`, `created_at timestamptz`, `bill_requested_at timestamptz NULL`, `closed_at timestamptz NULL`, `closed_total_minor bigint NULL`, `cancelled_at timestamptz NULL` | CK `channel IN (DINE_IN, TAKEAWAY)`. Для зала стол и ответственный обязательны, для навынос оба `NULL`. При самостоятельном открытии стола официантом `responsible_id = created_by_id`, при открытии кассиром или администратором проверяется назначение действующего официанта. CK `state IN (OPEN, CLOSED, CANCELLED)`. `closed_at` и `closed_total_minor ≥ 0` обязательны только в `CLOSED`, `cancelled_at` — только в `CANCELLED`. CK `0 ≤ discount_bp ≤ 10000`, `version > 0`. Частичный UQ `table_id WHERE state = 'OPEN' AND table_id IS NOT NULL`. |
| `ORDER_GUEST` — порядковый гость внутри заказа | `order_id bigint FK → SALES_ORDER`, `guest_no integer` | PK `(order_id, guest_no)`. «Гость N» формируется из номера. Гость 1 создаётся с заказом. |
| `ORDER_LINE` — набор одинаково настроенных порций | `order_id bigint FK → SALES_ORDER`, `line_no integer`, `guest_no integer NULL`, `item_id bigint FK → MENU_ITEM`, `item_name varchar(160)`, `base_price_minor bigint`, `course_id bigint NULL FK → COURSE`, `course_name varchar(80) NULL`, `course_sort_order integer NULL`, `comment varchar(500) DEFAULT ''` | PK `(order_id, line_no)`. FK `(order_id, guest_no) → ORDER_GUEST`, при `NULL` блюдо общее. CK `base_price_minor ≥ 0`. Атрибуты курса заполнены вместе либо все `NULL`. Название, цена и параметры курса — снимки. При первой отправке хотя бы одной порции строка и её модификаторы фиксируются. Состав строки меняется до первой отправки, дозаказ создаёт новые строки. |
| `LINE_MODIFIER` — выбор и снимок модификатора строки | `order_id bigint`, `line_no integer`, `modifier_id bigint FK → ITEM_MODIFIER`, `group_name varchar(100)`, `modifier_name varchar(100)`, `extra_minor bigint` | PK `(order_id, line_no, modifier_id)`, FK `(order_id, line_no) → ORDER_LINE`. CK `extra_minor ≥ 0`. Сервис проверяет принадлежность к блюду и ограничения группы. |
| `KITCHEN_BATCH` — отдельная отправка на кухню | `order_id bigint FK → SALES_ORDER`, `batch_no integer`, `sent_by_id bigint FK → EMPLOYEE`, `sent_at timestamptz` | PK `(order_id, batch_no)`. Каждая сохранённая партия содержит минимум одну отправленную порцию. |
| `PORTION` — отдельная единица приготовления и подачи | `order_id bigint`, `portion_no integer`, `line_no integer`, `batch_no integer NULL`, `state varchar(12)`, `started_at timestamptz NULL`, `ready_at timestamptz NULL`, `served_at timestamptz NULL`, `cancelled_at timestamptz NULL` | PK `(order_id, portion_no)`. FK `(order_id, line_no) → ORDER_LINE`. FK `(order_id, batch_no) → KITCHEN_BATCH`. CK `state IN (DRAFT, QUEUED, COOKING, READY, SERVED, CANCELLED)`. У `DRAFT` партии и отметок нет. `QUEUED`, `COOKING`, `READY`, `SERVED` имеют партию и обязательные отметки достигнутых стадий. При `SERVED → READY` `served_at` очищается. У `CANCELLED` обязательно `cancelled_at`, предыдущие отметки сохраняются. |

Каждая строка имеет минимум одну порцию, включая отменённые. Текущее количество — число действующих порций. Полного самостоятельного статуса строки нет. Кухня получает только порции с партией, включая отменённые после передачи. Для приготовляемых позиций сортировка по времени партии, затем по курсу и номеру порции внутри заказа. Таймер использует время партии. Редактирование справочника не меняет снимки. Добавление или обновление черновика проверяет текущее меню, отправка проверяет доступность блюд и допустимость выбранных модификаторов без изменения сохранённых цен.

## Финансы, аудит и повторы запросов

| Сущность и назначение | Поля PostgreSQL | Ограничения |
|---|---|---|
| `PAYMENT` — факт внутренней оплаты всего заказа | `order_id bigint PK FK → SALES_ORDER`, `amount_minor bigint`, `method varchar(8)`, `received_by_id bigint FK → EMPLOYEE`, `paid_at timestamptz` | Максимум один платёж на заказ. CK `amount_minor > 0`, `method IN (CASH, CASHLESS)`. Сумма равна `closed_total_minor` заказа. Платёж и закрытие фиксируются одной транзакцией. Запись неизменяема. |
| `AUDIT_EVENT` — событие журнала | `id bigint PK`, `actor_id bigint FK → EMPLOYEE`, `order_id bigint NULL FK → SALES_ORDER`, `action varchar(48)`, `subject_type varchar(48)`, `subject_ref varchar(100)`, `occurred_at timestamptz`, `reason varchar(500) NULL`, `before_state jsonb NULL`, `after_state jsonb NULL` | Только добавление. `subject_ref` — историческая ссылка вида «тип и идентификатор», без FK. Снимки содержат только разрешённые атрибуты и идентификаторы затронутых порций. Для скидок и вмешательств в отправленные позиции причина непустая. |
| `IDEMPOTENT_COMMAND` — результат изменяющей команды | `actor_id bigint FK → EMPLOYEE`, `operation varchar(48)`, `request_key uuid`, `request_hash char(64)`, `order_id bigint NULL FK → SALES_ORDER`, `status_code smallint`, `receipt jsonb`, `created_at timestamptz` | PK `(actor_id, operation, request_key)`. CK `200 ≤ status_code < 300`. Квитанция хранит минимальные данные об исполненной команде. Сохранение записи и результата атомарно. |

Гостевой счёт — расчётное представление всех действующих порций заказа. `bill_requested_at` хранит момент запроса, `closed_total_minor` фиксирует итог при закрытии. При положительном итоге сервис записывает один `PAYMENT`, при нулевом закрывает заказ без платежа. Проверки суммы, подачи и условий закрытия выполняются в общей транзакции. [Правила расчёта](../TZ.md#3-состав-заказа-деньги-и-отчётность)

## Нормализация и индексы

Предметные факты разнесены по сущностям, повторяющиеся наборы представлены дочерними строками. Историческое имя и цена в позиции описывают выбор на момент заказа. Итог закрытия относится к заказу, фактически принятая сумма — к платёжной записи. JSON применяется для неизменяемых снимков журнала и квитанций команд. Открытый счёт, статус стола и отчёты вычисляются из сохранённых данных.

Кроме индексов PK/UQ, нужны индексы для FK и типовых запросов. Занятость столов использует частичный UQ заказа. Для очереди — `PORTION(state, order_id, batch_no)` по отправленным порциям и `KITCHEN_BATCH(sent_at, order_id, batch_no)`. Для истории — `SALES_ORDER(state, closed_at, id)` и `SALES_ORDER(responsible_id, state, created_at)`. Для журнала — `AUDIT_EVENT(order_id, occurred_at)` и `AUDIT_EVENT(actor_id, occurred_at)`. Для отчётов — индекс `PORTION(order_id, state, line_no)` и обратный индекс `ORDER_LINE(item_id, order_id)`. Точный набор подтверждается `EXPLAIN` на демоданных и профиле нагрузки ЛР4.
