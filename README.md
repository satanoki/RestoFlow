# RestoFlow

**Автор:** Аблязов Тимур Арсенович

**Группа:** И-2-23

RestoFlow — учебное веб-приложение для автоматизации обслуживания в небольшом ресторане или кафе. Оно связывает работу зала, кассы, кухни и администратора, от приёма заказа за столом или навынос до внутреннего учёта оплаты и отчёта о продажах.

## Состояние проекта

Текущая версия — рабочий MVP на SQLite. В нём доступны заказы за столом и навынос, меню, кухонная очередь, фиксация оплаты, история и отчёты. В проекте ЛР1 подготовлена уточнённая целевая спецификация: три роли, персональный четырёхзначный PIN, основной зал из 11 столов, одна кухня, общий счёт по гостям и три способа внутренней оплаты. Новая редакция ТЗ и ERD ожидает согласования преподавателем. Эти функции ещё не реализованы в текущем MVP. Результаты предыдущих проверок и ограничения приведены в [матрице соответствия](docs/COMPLIANCE_MATRIX.md).

## Целевые модули

| Модуль | Назначение по ТЗ |
|---|---|
| POS | Стационарное рабочее место официанта и администратора. Все столы, навынос, перенос, общий пречек, расчёт, административные операции по правам. |
| Waiter | Мобильное рабочее место официанта. Весь зал и мои столы, приём и дозаказ, поиск, подача целых позиций, пречек и расчёт. |
| Kitchen | Одна активная очередь, курсы, модификаторы, комментарии, минутный таймер строки, готовность позиции и стоп-лист. |
| Office | Меню, сотрудники, история заказов, стоп-лист, отчёты и CSV, журнал действий. |

В целевой версии все четыре модуля используют персональный PIN из четырёх цифр, доступ ограничен доверенной локальной сетью. Текущий MVP по-прежнему использует вход с логином и паролем, описанный ниже.

## Технологический стек

| Область | Текущий MVP | Целевой проект |
|---|---|---|
| Сервер | Python 3.10, Django 5.2.17, Django REST Framework 3.16.1 | Python 3.13.17, Django 5.2.17, DRF 3.16.1, модульный монолит. Проверена совместимость текущего MVP на SQLite. |
| Клиент | React 18.3.1, TypeScript 5.8.3, Vite 6.4.6, Tailwind CSS 4.3.5 | React/TypeScript, четыре рабочих места в одном веб-клиенте. |
| Хранение | SQLite, Django ORM | PostgreSQL 16 (проверена 16.16), Psycopg 3.3.10, Django ORM. Целевые миграции, DAL и импорт справочников проверены в S1-05. |
| Развёртывание | Локальный запуск Django и Vite Preview из Windows CMD | Docker Compose, сервисы `frontend`, `backend` и `database`, единый HTTPS-вход и отдельный том PostgreSQL. |

Целевой API использует drf-spectacular 0.30.0 и drf-spectacular-sidecar 2026.10.1. Coverage.py, Ruff, Bandit и pip-audit проверены отдельно как инструменты следующих этапов.

## Проектная документация

- [Спецификация продукта](docs/PRODUCT_SPEC.md), [техническое задание](docs/TZ.md), [матрица прав](docs/permissions.md) и [состояния заказа](docs/order-states.md).
- Диаграммы архитектуры [C4 L1](docs/architecture/c4-context.md) и [C4 L2](docs/architecture/c4-containers.md).
- [ERD PostgreSQL](docs/database/erd.md) и [правила транзакций](docs/database/transactions.md).
- [План двух спринтов](docs/ROADMAP.md) и [матрица соответствия лабораторным](docs/COMPLIANCE_MATRIX.md).
- [Доска GitHub Projects](https://github.com/users/satanoki/projects/1) — 15 задач двух спринтов.

## Установка и запуск на Windows

Откройте **CMD** в корне репозитория. Нужны Python 3.10, доступный как `python`, и Node.js с npm. По предыдущей проверке запускался на Node.js 26. При первой установке нужен доступ к PyPI и npm. Активировать `.venv` вручную не требуется, скрипты используют её Python напрямую.

1. Выполните `setup.bat`. Скрипт создаёт `.venv`, устанавливает зависимости, собирает интерфейс, применяет миграции и заполняет SQLite вымышленными данными.
2. Выполните `start.bat`. Собранный интерфейс откроется по адресу [http://127.0.0.1:5173](http://127.0.0.1:5173). Django работает на порту 8000, Vite Preview — на 5173.
3. Для остановки закройте оба окна серверов или нажмите Ctrl+C в каждом.

SQLite хранится в `backend/db.sqlite3`. Заказы сохраняются после перезапуска. Для повторного добавления демосправочников выполните `.venv\Scripts\python.exe backend\manage.py seed_demo`. Уже существующие заказы и сотрудники при заполнении сохраняются.

## Демонстрация

У всех трёх **локальных демоаккаунтов** пароль `Demo2026!`. Эти учётные записи предназначены для демонстрационной базы.

| Логин | Доступ |
|---|---|
| `demo_admin` | Все экраны и операции, меню и сотрудники |
| `demo_waiter` | Столы, заказы, выдача, оплата, история и отчёты |
| `demo_cook` | Очередь кухни, приём, приготовление и готовность |

Демобаза содержит 31 блюдо в шести категориях, 12 столов и заказы за четыре недели. Для показа полного цикла в одной сессии войдите как администратор. Выберите свободный стол или «Навынос», добавьте позиции и комментарий. Заказ можно исправить до начала приготовления. Затем последовательно примите его, начните приготовление, отметьте готовым и выдайте. Зафиксируйте оплату и завершите заказ. Продажа отобразится в отчёте за день завершения.

Экран «Отчёты» показывает выручку, количество продаж, средний чек и популярные блюда за выбранный период. Оплата наличными и безналичная оплата фиксируются внутри приложения. В сумму выручки входят только завершённые оплаченные заказы. Для дат используются часовой пояс `Europe/Moscow` и календарный день заведения.

## Проверки MVP

Выполняйте из корня репозитория в CMD после `setup.bat`. Ручная активация `.venv` не требуется.

```bat
.venv\Scripts\python.exe backend\manage.py check
.venv\Scripts\python.exe backend\manage.py test pos
.venv\Scripts\python.exe backend\manage.py makemigrations --check --dry-run
npm.cmd --prefix frontend run typecheck
npm.cmd --prefix frontend run build
```

`backend/pos` содержит модели, правила операций и REST API. `frontend/src` содержит веб-интерфейс. Сценарий запуска предназначен для локальной демонстрации. Диплом, секреты и локальная база исключены из Git.

## Целевая PostgreSQL для разработки (S1-05)

`restoflow.settings_postgres` запускает приложение `restaurant` с целевой схемой и API. Рабочий MVP по-прежнему запускается через `setup.bat` и `start.bat` со своим приложением `pos`, окружением `.venv` и SQLite. Заказы и сотрудники MVP остаются в SQLite. Последняя опубликованная точка перед технической приёмкой ЛР2 — `2e39d67` в `develop`.

Выполняйте команды в **VS Code → PowerShell** из корня репозитория. Нужны Python 3.13.17 и запущенный Docker Desktop. При необходимости подставьте путь к установленному Python 3.13.17. Активация окружений не нужна.

```powershell
& "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe" -m venv .venv-pg
.\.venv-pg\Scripts\python.exe -m pip install -r backend/requirements-postgres.txt
if (-not (Test-Path .env.postgres)) {
    .\.venv-pg\Scripts\python.exe -c "from pathlib import Path; from secrets import token_hex; Path('.env.postgres').write_text('RESTOFLOW_PG_PASSWORD='+token_hex(24)+'\nRESTOFLOW_DJANGO_SECRET_KEY='+token_hex(32)+'\n', encoding='ascii')"
}
Get-Content .env.postgres | ForEach-Object {
    if ($_ -match '^([A-Z_]+)=(.*)$') {
        [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2], 'Process')
    }
}
$env:DJANGO_SETTINGS_MODULE = 'restoflow.settings_postgres'
```

`.env.postgres` содержит локальные секреты и игнорируется Git. Сохраните этот файл для повторного запуска с тем же томом. При первом запуске проверьте, что порт 55432 свободен и ресурсы проекта `restoflow` не заняты. Если порт занят, задайте другой свободный порт через `RESTOFLOW_PG_PORT` в той же сессии PowerShell. PostgreSQL доступна только через `127.0.0.1`. Compose создаёт отдельную сеть и том проекта и запускает только БД.

```powershell
Get-NetTCPConnection -LocalPort 55432 -State Listen -ErrorAction SilentlyContinue
docker compose ls -a
docker compose --env-file .env.postgres -p restoflow -f compose.postgres.yml config --quiet
docker compose --env-file .env.postgres -p restoflow -f compose.postgres.yml up -d --wait postgres
.\.venv-pg\Scripts\python.exe backend/manage.py check
.\.venv-pg\Scripts\python.exe backend/manage.py migrate
.\.venv-pg\Scripts\python.exe backend/manage.py seed_restaurant
.\.venv-pg\Scripts\python.exe backend/manage.py makemigrations --check --dry-run
.\.venv-pg\Scripts\python.exe backend/manage.py test restaurant --verbosity 2
```

## Расширенные тесты и покрытие (S1-07)

Из корня проекта в **VS Code → PowerShell** загрузите настройки PostgreSQL из `.env.postgres` и выберите `restoflow.settings_postgres`. Команды используют отдельную `.venv-pg` напрямую. Django создаёт тестовую `restoflow_test` и освобождает её после прогона.

```powershell
.\.venv-pg\Scripts\python.exe -m pip install -r backend/requirements-test.txt
.\.venv-pg\Scripts\python.exe -B -m coverage run --rcfile=backend/.coveragerc backend/manage.py test restaurant --noinput
.\.venv-pg\Scripts\python.exe -B -m coverage report --rcfile=backend/.coveragerc
.\.venv-pg\Scripts\python.exe -B -m coverage html --rcfile=backend/.coveragerc
.\.venv-pg\Scripts\python.exe -B backend/manage.py spectacular --validate --fail-on-warn --file NUL
```

HTML-отчёт находится в `htmlcov/index.html`. Для повторяемой проверки гонок запустите следующие команды в отдельном процессе PowerShell или после завершения основного набора.

```powershell
$env:RESTOFLOW_RACE_REPEATS = '20'
try {
    .\.venv-pg\Scripts\python.exe -B backend/manage.py test restaurant --tag postgres_race --noinput --verbosity 2
} finally {
    Remove-Item Env:\RESTOFLOW_RACE_REPEATS
}
```

Методика и фактические результаты приведены в [протоколе проверок](docs/testing.md).

### Swagger на локальном HTTPS

На S1-08 пользователь проверил Swagger в отдельном профиле Microsoft Edge. Вход трёх ролей, карта и меню, открытие стола, повтор UUID и разграничение прав подтверждены вручную. После прогона в демобазе сохранён один открытый заказ на столе 1. Для следующего прогона выберите свободный стол. Полная оплата подтверждена автоматическими тестами. [Результаты приёмки](docs/testing.md#ручная-проверка-swagger-и-техническая-приёмка-лр2-s1-08)

Используйте тот же терминал и загруженные переменные, включая два ключа PIN. Профиль `restoflow.settings_swagger_local` работает с отдельной базой `restoflow_swagger`. Если базы ещё нет, создайте её один раз в контейнере RestoFlow.

```powershell
docker compose --env-file .env.postgres -p restoflow -f compose.postgres.yml exec -T postgres psql -U restoflow -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE restoflow_swagger"
```

Команда создаёт пустую демобазу. Следующие команды применяют к ней миграции, импортируют меню и зал и запрашивают PIN трёх демосотрудников скрытым вводом. Сохраните выбранные PIN для входа в демонстрационные сессии.

```powershell
.\.venv-pg\Scripts\python.exe -B backend/manage.py migrate --noinput --settings=restoflow.settings_swagger_local
.\.venv-pg\Scripts\python.exe -B backend/manage.py seed_restaurant --settings=restoflow.settings_swagger_local
.\.venv-pg\Scripts\python.exe -B backend/manage.py seed_demo_employees --settings=restoflow.settings_swagger_local
```

Для нового сертификата `localhost` можно использовать OpenSSL из Git for Windows. Команда не добавляет сертификат в хранилище доверия. При наличии подходящего сертификата и ключа используйте их в команде запуска.

```powershell
New-Item -ItemType Directory -Force .local-swagger | Out-Null
$openssl = "$env:ProgramFiles\Git\usr\bin\openssl.exe"
& $openssl req -x509 -newkey rsa:2048 -nodes -quiet -sha256 -days 7 -subj '/CN=localhost' -addext 'subjectAltName=DNS:localhost' -addext 'basicConstraints=critical,CA:FALSE' -keyout .local-swagger/localhost.key -out .local-swagger/localhost.crt
Get-NetTCPConnection -LocalPort 8443 -State Listen -ErrorAction SilentlyContinue
.\.venv-pg\Scripts\python.exe -B backend/manage.py serve_swagger --settings=restoflow.settings_swagger_local --cert .local-swagger/localhost.crt --key .local-swagger/localhost.key
```

Сервер занимает только `127.0.0.1:8443`. Для браузера нужен доверенный сертификат `localhost`. Добавление созданного сертификата в доверенные требует отдельного согласования. После проверки адреса [https://localhost:8443/docs/](https://localhost:8443/docs/) выполните следующие шаги.

1. Выполните `GET /api/auth/csrf/` и скопируйте `csrf_token` в поле `X-CSRFToken` команды `POST /api/auth/login/`. Передайте PIN строкой и `"module": "Waiter"`.
2. Проверьте сессию через `GET /api/auth/me/`. Возьмите `id` свободного стола из `GET /api/floor/`. После входа снова получите CSRF-токен.
3. Выполните `POST /api/orders/` с `{"table_id": 1}`, подставив найденный ID. Для поля `Idempotency-Key` используйте `(New-Guid).Guid` из PowerShell. Повторите команду с тем же UUID, токеном и телом, чтобы получить ту же квитанцию.

Остановите локальный сервер через Ctrl+C. Файлы `.local-swagger/`, включая закрытый ключ, исключены из Git.

`migrate` создаёт схему в `restoflow`. Тесты создают и удаляют отдельную `restoflow_test` на том же локальном сервере. Первый импорт добавляет 21 категорию, 164 карточки, 186 вариантов, 42 группы, 140 модификаторов и 11 столов. Повторный запуск сопоставляет строки по уникальным ключам. При конфликте откатывается весь импорт. Цены уже в копейках. Исходные подписи `source_name` и `portion_label`, примечания, название зала и положение входа остаются в JSON как метаданные.

### Схема и DAL

- Составные PK объявлены через Django 5.2 `CompositePrimaryKey`. Обратимая миграция `0002_composite_foreign_keys` создаёт три физических FK для гостя, партии и строки модификатора. Пустой номер гостя или партии допустим согласно ERD. [Миграции](backend/restaurant/migrations/)
- DAL работает с локальными номерами в пределах заказа и ищет квитанции по сотруднику, операции и UUID. Блокировки берутся внутри транзакции вызывающего сервиса. В PostgreSQL проверяются однотабличные ограничения и связи. Сопоставление оплаты с итогом заказа, проверка времени партии и переходы состояний требуют транзакционных сервисов. [DAL](backend/restaurant/dal.py) · [Правила транзакций](docs/database/transactions.md)
- Физические уточнения к логической ERD. Поля `pin_lookup` и `request_hash` имеют тип `varchar(64)` с проверкой на ровно 64 шестнадцатеричных символа в нижнем регистре. Базовая модель Django добавляет служебное поле `last_login`. Денежные поля хранятся как `bigint`, сумма частей платежа проверяется с приведением к `numeric` для защиты от переполнения. [Модели](backend/restaurant/models.py) · [ERD](docs/database/erd.md)

## Целевой API и OpenAPI (S1-06)

Профиль PostgreSQL требует HTTPS и использует защищённые cookies. Для работы через доверенный TLS-прокси привяжите сервер Django к loopback, настройте прокси на перезапись `X-Forwarded-Proto` и задайте `RESTOFLOW_TLS_PROXY=1`. При передаче адреса клиента прокси должен установить `X-Forwarded-For` по адресу соединения. Добавьте адрес непосредственного прокси в `RESTOFLOW_TRUSTED_PIN_PROXIES` и имя HTTPS-хоста в `DJANGO_ALLOWED_HOSTS`. Без списка доверенных прокси лимит использует адрес непосредственного соединения. Публичный доступ к PIN-входу не предусмотрен.

Для PIN-входа задайте два разных случайных значения длиной от 32 байт в `RESTOFLOW_PIN_LOOKUP_KEY` и `RESTOFLOW_PIN_VERIFY_KEY` через менеджер секретов или локальный игнорируемый `.env.postgres`. Сохраняйте ключи между запусками с той же базой. Например, после создания `.env.postgres` один раз выполните из корня проекта в **VS Code → PowerShell** и затем загрузите переменные командой `Get-Content` из предыдущего раздела.

```powershell
@'
from pathlib import Path
from secrets import token_hex

path = Path(".env.postgres")
names = {line.partition("=")[0] for line in path.read_text(encoding="ascii").splitlines()}
keys = ("RESTOFLOW_PIN_LOOKUP_KEY", "RESTOFLOW_PIN_VERIFY_KEY")
missing = [key for key in keys if key not in names]
if missing:
    with path.open("a", encoding="ascii") as output:
        output.write("\n" + "\n".join(f"{key}={token_hex(32)}" for key in missing) + "\n")
'@ | .\.venv-pg\Scripts\python.exe -
```

Для локальной демонстрации в целевом профиле выполните `.\.venv-pg\Scripts\python.exe backend/manage.py seed_demo_employees`. Команда запросит три разных четырёхзначных PIN скрытым вводом. Она сопоставляет уже созданные демоаккаунты и завершает импорт при конфликте, сохраняя исходные записи. PIN не нужно сохранять в `.env.postgres`. На стороне сервера ищется HMAC-индекс, проверка выполняется хешером Django над отдельно преобразованным PIN.

Миграция `0003_pin_attempt_bucket` добавляет инфраструктурную таблицу `pin_attempt_bucket` с ключом, счётчиком и временем окончания окна. PostgreSQL обновляет счётчик атомарно. Лимит составляет 20 попыток в минуту на источник с учётом общего IP и 60 в минуту на весь сервис. При исчерпании возвращаются `429` и `Retry-After`. Срок ограничения связан с окном, учётная запись не блокируется. Таблица не хранит PIN, ID сотрудников или открытые IP-адреса и не входит в предметную ERD.

На HTTPS-адресе Swagger UI доступен по `/docs/`, схема OpenAPI **3.0.3** по `/api/schema/`. Ресурсы Swagger раздаются локально. Получите CSRF-токен из `GET /api/auth/csrf/` и передайте его в `X-CSRFToken` при входе и изменяющих запросах. После входа токен обновляется. Браузер передаёт сессионную cookie автоматически. Изменяющие команды заказа требуют `Idempotency-Key` с UUID и, после открытия стола, текущую `version`. При сетевом повторе сохраните UUID и тело команды.

Вертикаль включает карту зала, меню, открытие стола, добавление и отправку блюд, выпуск курса, готовность, подачу, общий пречек, оплату и чтение продажи. Кухонные ответы исключают финансовые поля. Схему и тесты проверяйте из корня в той же PowerShell-сессии с целевым профилем.

```powershell
.\.venv-pg\Scripts\python.exe -m pip check
.\.venv-pg\Scripts\python.exe backend/manage.py spectacular --validate --fail-on-warn --file NUL
.\.venv-pg\Scripts\python.exe backend/manage.py test restaurant --verbosity 2
```

### Управление заказами (S2-01A)

`GET /api/orders/` возвращает открытые заказы, при необходимости с фильтром `channel=DINE_IN` или `channel=TAKEAWAY`. Канал навынос доступен в POS. Для его открытия передайте `{"channel":"TAKEAWAY"}` в `POST /api/orders/`. Сервер запишет автора и создаст Гостя 1. Для зала по-прежнему можно передавать `table_id` без `channel`.

Пути в таблице начинаются с `/api/orders/{order_id}/`. Для каждой изменяющей команды нужны CSRF и UUID. Версию передавайте в JSON, для `DELETE` — в query-параметре `version`.

| Метод и путь | Действие |
|---|---|
| `PATCH lines/{line_no}/` | Изменить поля черновика или перенести целую строку через `guest_no`. Значение `null` обозначает общую секцию. Для отправленной строки доступно только перераспределение. |
| `DELETE lines/{line_no}/` | Логически удалить черновик. Тот же переход доступен через `PATCH` с `quantity: 0`. Если заказ ещё не отправлялся, удаление последней строки отменяет его. Если отправка уже была, администратор в POS отменяет заказ с причиной через `POST cancel/`. |
| `POST guests/`, `DELETE guests/{guest_no}/` | Добавить гостя или логически удалить пустого гостя. В заказе остаётся хотя бы один гость. |
| `POST lines/{line_no}/cancel/`, `POST lines/{line_no}/replace/` | Отменить отправленную строку или атомарно заменить её новым черновиком. Требуются администратор в POS и `reason` в JSON. Замена принимает поля добавления строки. Если `guest_no` опущен, сохраняется секция исходной строки. |
| `POST cancel/` | Отменить заказ. После первой отправки нужны администратор в POS и `reason`. |
| `POST discount/` | Установить общую скидку `discount_bp` от 0 до 10000. Ноль снимает скидку. Требуются администратор в POS и `reason`. |
| `POST move/`, `POST responsible/` | Перенести заказ зала на свободный `table_id` или сменить ответственного на действующего официанта `responsible_id`. Назначение доступно администратору в POS. |

Перед этими изменениями активный пречек снимается отдельной командой `POST bill/cancel/`. В деталях заказа `sections` содержит суммы гостей и общей секции до скидки. Дополнительно доступны `subtotal_minor`, `discount_bp` и общий `total_minor`. Если прав на заказ больше нет, сохранённая квитанция команды недоступна.

### Меню и кухня (S2-01B)

Целевой API PostgreSQL использует текущую сессию сотрудника. Для изменений нужны CSRF и заголовок `Idempotency-Key` с UUID. При сетевом повторе сохраните адрес, данные и ключ. Перед возвратом квитанции сервер проверяет текущие права. Изменение, аудит и квитанция сохраняются атомарно.

#### Каталог и поиск

`GET /api/menu/` возвращает активное дерево меню. Параметр `q` ищет по названию блюда во всех категориях. Пример запроса с английской раскладкой для слова «пицца» — `GET /api/menu/?q=gbwwf`. Пустой запрос возвращает весь каталог. Максимальная длина — 160 символов.

Поиск игнорирует регистр, учитывает подстроки и раскладки RU/EN. От четырёх символов допускается одна вставка, потеря, замена или перестановка соседних букв. Сначала идут точные совпадения. Внутри категории блюда сортируются по качеству совпадения, категории — по лучшему результату. Все размеры остаются в карточке. Временный стоп сохраняет видимость в каталоге и поиске.

#### Управление в Office

Только администратор в Office. Чтение через общий каталог. Для создания используйте `POST /api/menu/{ресурс}/`, для изменения — `PUT /api/menu/{ресурс}/{id}/` со всеми редактируемыми полями. Ответ содержит `id`. Цены и доплаты указываются целыми копейками.

| Ресурс | Редактируемые поля | Дополнительно при создании |
|---|---|---|
| `categories` | `name`, `sort_order` | — |
| `items` | `name`, `category_id` | `variant` с названием и ценой первого варианта |
| `variants` | `name`, `price_minor` | `item_id` |
| `groups` | `name`, `min_choices`, `max_choices` | `variant_id`, массив `options` с полями модификаторов при необходимости |
| `modifiers` | `name`, `extra_minor`, `max_quantity` | `group_id` |

Минимум и максимум группы относятся к числу разных выбранных модификаторов. Количество каждого ограничивает `max_quantity`. Группа должна содержать достаточно неархивных модификаторов для минимального выбора. Для обязательной группы передайте их сразу в `options`.

`DELETE /api/menu/{ресурс}/{id}/` архивирует запись. Сначала перенесите или архивируйте активные блюда категории. Последний вариант активного блюда архивировать нельзя. Архив скрывает всю ветку каталога. Исторические ссылки, названия, цены и доплаты в заказе сохраняются. Уникальность названий по ERD распространяется и на архив.

#### Стоп-лист

`POST /api/menu/{ресурс}/{id}/availability/` принимает `{"is_available": false}` для постановки на стоп и `true` для снятия. Ресурсы — `items`, `variants`, `modifiers`. Доступ имеют повар в Kitchen и администратор в Kitchen или Office. Квитанция содержит только `id`.

`is_available` хранит собственный флаг объекта. Вариант доступен для заказа (`is_orderable`), если разрешены блюдо и вариант и хватает доступных модификаторов в каждой обязательной группе. Блюду достаточно одного такого варианта. Сервер проверяет конкретный выбор при добавлении и повторно при отправке. Уже отправленные строки остаются на кухне.

#### Массовая готовность и опрос

В Kitchen повар или администратор отправляет `POST /api/orders/{order_id}/batches/{batch_no}/ready/`. Пример тела — `{"version": 7, "line_nos": [1, 3]}`. Нужны все строки этой партии в состоянии `QUEUED` с выпущенным курсом. При несовпадении версии, состава или отсутствии доступных строк сервер возвращает `409`. Перечитайте очередь перед новой командой. При успехе ответ содержит `order_id`, `version`, `batch_no`, `line_nos`. Версия увеличивается один раз. Время отправки сохраняется, ожидающие курса строки остаются в очереди. Kitchen получает данные без цен, доплат и сумм.

Для периодического опроса используются `GET /api/menu/`, `/api/floor/`, `/api/orders/`, `/api/orders/{order_id}/` и `/api/kitchen/batches/` в рамках прав модуля. Ответы запрещают кеширование (`Cache-Control: no-store`). Целевой интервал опроса — до 3 секунд. Проверка обновления устройств за ≤5 секунд по NFR-02 остаётся до интеграции клиента.
