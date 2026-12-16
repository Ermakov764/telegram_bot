---
комплект: Биржа интеллектуального труда MVP
версия: "1.1"
дата: 01.12.2026
назначение: архитектура «свой backend + Bot API + Helpdesk (Mini App / веб)»
связанные: 03_АРХИТЕКТУРА.md, 09_API_И_TELEGRAM.md, 11_ТЕХНИЧЕСКОЕ_ЗАДАНИЕ_TELEGRAM_БОТ.md
референс_код: project/telegram_bot_test
---

# Архитектура: бот, backend и Helpdesk менеджера

Документ фиксирует **целевую** схему взаимодействия ролей с системой: заказчик и исполнитель — только через **личку с ботом**; менеджер — через **бот (push и быстрые действия)** и **Mini App / веб Helpdesk** (очередь, карточки, обезличенные чаты). Истина данных — **PostgreSQL** и доменные сервисы, а не Telegram-группы с темами.

Общий обзор монолита и деплоя — в [03_АРХИТЕКТУРА.md](03_АРХИТЕКТУРА.md). Поведение бота и паттерны UX — в [11_ТЕХНИЧЕСКОЕ_ЗАДАНИЕ_TELEGRAM_БОТ.md](11_ТЕХНИЧЕСКОЕ_ЗАДАНИЕ_TELEGRAM_БОТ.md).

---

## 1. Идея в одном абзаце

**«Биржа интеллектуального труда»** строится как **модульный монолит**: Telegram-бот (Aiogram) и Helpdesk (Telegram Mini App или тот же фронт в браузере) — **тонкие клиенты**; все решения по статусам, деньгам, назначению исполнителя и правам доступа принимает **backend**. Переписка хранится **по заявке/заказу** и по **каналу** (`customer_manager` | `executor_manager`), а не «один чат на контакт». Заказчик и исполнитель **никогда** не общаются друг с другом; менеджер видит **два изолированных треда** на заказ, участники — только свой.

Учебный прототип `telegram_bot_test` повторяет эту логику на `MemoryStore` (`data/store.json`) и уже содержит зачаток Mini App (`webapp/manager_chat/`, `bot/webapp_api.py`). В продакшене те же контракты реализуются через PostgreSQL, outbox и RBAC (§06).

---

## 2. Схема слоёв (flowchart)

```mermaid
flowchart TB
    subgraph clients[Пользователи Telegram]
        C[Заказчик]
        E[Исполнитель]
        M[Менеджер]
    end

    subgraph tg_surface[Поверхность Telegram]
        BOT[Бот Aiogram]
        MINI[Mini App / веб Helpdesk]
    end

    subgraph core[Ваш backend]
        API[FastAPI / сервисы]
        DOM[Домен: Applications Orders Payments Matching Conversations WorkTasks]
    end

    subgraph infra[Инфраструктура]
        PG[(PostgreSQL)]
        S3[S3 файлы]
        RD[Redis]
        W[Celery]
    end

    C <-->|ЛС только бот| BOT
    E <-->|ЛС только бот| BOT
    M <-->|push кнопки| BOT
    M <-->|список чаты цена| MINI
    BOT --> DOM
    MINI --> DOM
    DOM --> PG
    DOM --> S3
    W --> DOM
    DOM --> RD
    W --> PG
```

**Чтение схемы:**

- Стрелки **к BOT** — все операционные сообщения и файлы заказчика/исполнителя идут **только в личку с ботом**.
- Менеджер **не** ведёт переписку с клиентом в нативном чате Telegram; в Helpdesk пишет в систему → домен → бот доставляет клиенту.
- **BOT** и **MINI** вызывают **один и тот же домен** (не дублируют бизнес-правила).
- **Celery** читает очереди и outbox, трогает домен и БД; **Redis** — брокер и блокировки; **S3** — тела файлов, метаданные в PG.

---

## 3. Слой: пользователи Telegram (`clients`)

| Роль | Интерфейс | Запрещено |
|------|-----------|-----------|
| **Заказчик** | ЛС с ботом: заявка, «Мои заявки», диалог с менеджером, оплата | Писать исполнителю, видеть его контакт |
| **Исполнитель** | ЛС с ботом: офферы, «Мои заказы», сдача, диалог по **конкретному order_id** | Писать заказчику, видеть цену клиента и ленту «клиент — менеджер» |
| **Менеджер** | ЛС с ботом: уведомления, claim, confirm оплаты, fallback-чат; **Mini App** — основная работа | Прямой `@` клиента в UI по умолчанию; quality/оплата по своему заказу как исполнитель — без второго проверяющего |

Идентификация: `telegram_id`; переключение ролей — `active_role`. Один аккаунт **не** совмещает `customer` и `executor`.

---

## 4. Слой: поверхность Telegram (`tg_surface`)

### 4.1. Бот (Aiogram 3)

**Ответственность:** FSM, reply/inline-клавиатуры, приём файлов, `callback_query`, доставка исходящих из outbox в ЛС.

| Роль | Функции бота |
|------|----------------|
| Заказчик | Мастер заявки, карточки, `CustomerChatRoom`, «Я оплатил» |
| Исполнитель | (целевой) офферы, сдача, чат по заказу |
| Менеджер | Меню очередей, карточка заявки, FSM котировки, `mgr:payok` / `mgr:payno`, кнопка **«📱 Панель»** → Mini App |

Бот **не** является источником истины: при перезапуске состояние восстанавливается из backend/хранилища.

**Прототип:** `python -m bot`; при `WEBAPP_PUBLIC_URL` в том же процессе поднимается uvicorn для API Mini App.

### 4.2. Mini App Helpdesk (основной выбор MVP)

**Ответственность:** inbox менеджера — список заявок/заказов, **две вкладки** переписки (клиент | исполнитель), котировка, позже — quality, assign.

- **Mini App** — `webapp/manager_chat/` (HTML/CSS/JS), кнопка в боте **«📱 Панель»** (`WebAppInfo` → `WEBAPP_PUBLIC_URL`).
- **Веб в браузере** — опционально позже: тот же API, другая оболочка авторизации (см. §13).

Обезличивание: в списке — «Заказчик» + short id заявки/заказа, без `@username` и телефона; раскрытие логина — отдельное действие с audit (§06).

**Уведомления:** бот присылает их менеджерам в личные сообщения и открывает нужный экран Mini App. Ответственный менеджер получает события по своей заявке; свободная заявка — все действующие менеджеры.

Подробные диаграммы Mini App — **§12–§13**; сквозное взаимодействие ролей — **§11**.

---

## 5. Слой: backend (`core`)

### 5.1. FastAPI и HTTP

- Версия API: `/api/v1/` (см. [09_API_И_TELEGRAM.md](09_API_И_TELEGRAM.md)).
- Эндпоинты менеджера для Helpdesk (минимум): inbox, сообщения по `application_id` / `order_id`, quote, claim/complete `work_tasks`.
- Webhook Telegram (прод) или polling (разработка) — вход в тот же домен.

### 5.2. Доменные модули (`DOM`)

Единый сервисный слой; вызовы из bot handlers, Mini App API и REST.

| Модуль | Назначение |
|--------|------------|
| **Applications** | Заявка до первой оплаты, файлы, лимиты |
| **Orders** | Заказ после confirm, части, transitions |
| **Payments** | График, report-paid, confirm/reject |
| **Matching** | Офферы, accept/reject, таймауты, manual/force assign |
| **Conversations** | Сообщения по объекту + канал; доставка через бота |
| **WorkTasks** | Очередь менеджера: quote, payment_verify, customer_message, quality, … |
| **Quality / Delivery / Payouts** | Сдача, выдача, начисления (см. 03, 05, 07) |
| **Notifications** | Outbox, шаблоны |
| **Auth / RBAC** | Роль, объект, 403 на чужой id |

**Инвариант:** изменение статуса и запись в outbox — в **одной транзакции** с PostgreSQL.

### 5.3. Привязка диалога к заказу, а не к «контакту»

- Каждое сообщение: `application_id` **или** `order_id`, канал `customer_manager` | `executor_manager`.
- Несколько активных заявок у одного `telegram_id` — выбор контекста перед отправкой (бот) или выбор карточки (Helpdesk).
- После `close` — тред только чтение; новый заказ — новый тред.

---

## 6. Слой: инфраструктура (`infra`)

| Компонент | Роль |
|-----------|------|
| **PostgreSQL** | Единственный источник истины: пользователи, заявки, заказы, платежи, сообщения, work_tasks, audit, outbox |
| **S3 / MinIO** | Файлы; выдача presigned с проверкой прав на каждую новую ссылку |
| **Redis** | Брокер Celery, блокировки офферов/claim |
| **Celery** | Таймеры офферов, неактивность заявок, доставка outbox, очистка файлов по retention |

---

## 7. Потоки данных (кратко)

**Клиент пишет менеджеру**

1. Заказчик → бот → домен: запись в `customer_manager`, задача `customer_message`.
2. Outbox → push менеджеру; обновление inbox в Mini App.
3. Менеджер отвечает в Helpdesk → домен → бот → ЛС заказчика; задача закрывается.

**Менеджер подтверждает оплату**

1. Inline в ЛС или действие в карточке Helpdesk → `PaymentService.confirm`.
2. Транзакция: платёж, создание `order`, `awaiting_executor`, закрытие `payment_verify`, outbox.

**Исполнитель (целевой)**

1. Outbox `executor.offer_created` → бот → ЛС.
2. Accept → домен → материалы (S3); канал `executor_manager` открыт на `order_id`.

---

## 8. Соответствие прототипу `telegram_bot_test`

| Целевой слой | Прототип сейчас |
|--------------|-----------------|
| DOM + PG | `bot/storage.py` → `data/store.json` |
| Conversations | `manager_inbox`, `conversation_for_application` |
| WorkTasks | `work_tasks`, `payment_verify`, claim |
| BOT | handlers customer/manager/executor |
| MINI | `webapp/manager_chat/`, `bot/webapp_api.py` (заявки, чат клиент, цена) |
| Уведомления | `bot/manager_delivery.py` — личные сообщения ответственному менеджеру |
| Celery / Redis / S3 | не подключены; файлы и уведомления упрощены |

Переход: вынести домен в сервисы + PostgreSQL, расширить Mini App (заказы, вкладка исполнитель, без PII в списке), оставить бот тонким клиентом.

---

## 11. Диаграммы взаимодействия (целевой MVP, акцент на Mini App)

### 11.1. Общая модель «звезда» и каналы сообщений

```mermaid
flowchart LR
    subgraph star[Менеджер в центре]
        M[Менеджер]
        MINI[Mini App]
        M --> MINI
    end

    C[Заказчик] <-->|канал customer_manager| M
    E[Исполнитель] <-->|канал executor_manager| M
    C -.->|запрещено| E

    C <-->|ЛС бот| BOT[Бот]
    E <-->|ЛС бот| BOT
    MINI --> API[Домен + БД]
    BOT --> API
    API -->|deliver outbox| BOT
```

Менеджер **не** пишет в `@клиент`. Все исходящие к заказчику и исполнителю проходят **домен → бот → ЛС** получателя.

### 11.2. Открытие Mini App и загрузка inbox

```mermaid
sequenceDiagram
    autonumber
    participant M as Менеджер
    participant TG as Telegram Client
    participant MINI as Mini App WebView
    participant API as FastAPI / webapp_api
    participant DOM as Домен + Store/PG
    participant BOT as Бот

    M->>TG: Кнопка «📱 Панель»
    TG->>MINI: Открыть WEBAPP_PUBLIC_URL + initData
    MINI->>MINI: Telegram.WebApp.ready / expand
    MINI->>API: GET /api/manager/applications<br/>Header: X-Telegram-Init-Data
    API->>API: safe_parse_webapp_init_data + is_manager
    API->>DOM: inbox / manager_active_applications
    DOM-->>API: список карточек
    API-->>MINI: JSON applications[]
    MINI->>MINI: renderAppList (без PII)

    Note over M,BOT: Параллельно push в ЛС бота не обязателен для открытия панели
```

**Прототип:** эндпоинты в `bot/webapp_api.py`; проверка в `bot/webapp_auth.py`. При `WEBAPP_DEV_BYPASS` — заголовок `X-Dev-Manager-Id` только для разработки.

### 11.3. Заказчик пишет → менеджер отвечает из Mini App

```mermaid
sequenceDiagram
    autonumber
    participant C as Заказчик
    participant BOT as Бот Aiogram
    participant DOM as Домен
    participant PG as PostgreSQL
    participant OUT as Outbox / notify
    participant M as Менеджер
    participant MINI as Mini App

    C->>BOT: Текст в CustomerChatRoom<br/>(контекст application_id)
    BOT->>DOM: append message, channel=customer_manager
    DOM->>PG: TX: message + work_task customer_message
    DOM->>OUT: notify manager (badge, опционально push)
    OUT->>BOT: sendMessage менеджеру «клиент написал»
    BOT->>M: Push + inline «Открыть панель»

  M->>MINI: Выбор карточки заявки
    MINI->>DOM: GET .../messages
    DOM-->>MINI: лента customer_manager

    M->>MINI: Ввод ответа → Отправить
    MINI->>DOM: POST .../messages { text }
    DOM->>PG: TX: log_manager_out
    DOM->>BOT: deliver_to_customer
    BOT->>C: Сообщение от бота (Менеджер)
    DOM->>DOM: complete customer_message task
```

История **привязана к `application_id`** (позже continuity на `order_id` после оплаты). Два заказа одного клиента — **две карточки**, два треда.

### 11.4. Быстрое действие в боте vs то же в Mini App

```mermaid
flowchart TB
    subgraph actions[Одна операция — один доменный сервис]
        PAY[payment_verify confirm/reject]
        QUOTE[quote_sent]
        CLAIM[work_task claim]
    end

    BOT_IN[Бот: inline mgr:payok / FSM цена] --> PAY
    BOT_IN --> QUOTE
    BOT_IN --> CLAIM

    MINI_IN[Mini App: кнопки в карточке] --> PAY
    MINI_IN --> QUOTE
    MINI_IN --> CLAIM

    PAY --> PG[(PostgreSQL)]
    QUOTE --> PG
    CLAIM --> PG
```

Менеджер может подтвердить оплату **в ЛС** (удобно с телефона на ходу) или из **карточки** Mini App; оба пути вызывают **один** `PaymentService.confirm` — без дублирования логики в фронте.

### 11.5. После оплаты: два треда на заказ (целевой)

```mermaid
sequenceDiagram
    participant MINI as Mini App
    participant DOM as Домен
    participant BOT as Бот
    participant C as Заказчик
    participant E as Исполнитель

    Note over DOM: order создан, executor назначен

    M->>MINI: Вкладка «Клиент»
    MINI->>DOM: GET order/.../messages?channel=customer_manager
    M->>MINI: Сообщение исполнителю не отправляется из этой вкладки

    M->>MINI: Вкладка «Исполнитель»
    MINI->>DOM: GET order/.../messages?channel=executor_manager
    M->>MINI: Текст для исполнителя
    DOM->>BOT: deliver_to_executor
    BOT->>E: ЛС (без ленты клиента)

    Note over C,E: Заказчик не видит вкладку «Исполнитель»
```

**Прототип:** вкладка «Исполнитель» и API по `order_id` — в разработке; сейчас Mini App знает только `application_id`.

### 11.6. Файлы и уведомления (обход Mini App)

```mermaid
sequenceDiagram
    participant C as Заказчик
    participant BOT as Бот
    participant S3 as S3
    participant DOM as Домен
    participant MINI as Mini App

    C->>BOT: Документ в заявку
    BOT->>DOM: метаданные file
    DOM->>S3: PUT presigned
    Note over MINI: Менеджер открывает файл из карточки<br/>GET presigned + RBAC на каждую выдачу
    MINI->>DOM: presigned view
    DOM-->>MINI: URL TTL 30 мин
```

---

## 12. Архитектура Mini App (компоненты и потоки)

### 12.1. Развёртывание и границы

```mermaid
flowchart TB
    subgraph telegram[Telegram]
        BTN[Кнопка WebApp в боте]
        WV[WebView Mini App]
    end

    subgraph host[HTTPS хост WEBAPP_PUBLIC_URL]
        STATIC[static: index.html app.js styles.css]
        UVI[uvicorn FastAPI webapp_api]
    end

    subgraph process[Процесс python -m bot]
        POLL[Aiogram polling]
        UVI
        POLL -.->|общий store / будущий PG| DOM[Домен]
        UVI --> DOM
    end

    BTN --> WV
    WV -->|initData + fetch API| UVI
    WV --> STATIC
    POLL -->|deliver_to_customer| TGAPI[Telegram Bot API]
```

Требования: **HTTPS** (ngrok, домен), `BOT_TOKEN` для проверки `initData`, `MANAGER_TELEGRAM_IDS` или роль `manager` в store.

### 12.2. Структура экранов (UI flowchart)

```mermaid
flowchart TB
    START([Менеджер открыл панель]) --> AUTH{initData OK<br/>is_manager?}
    AUTH -->|нет| ERR[Экран ошибки 403]
    AUTH -->|да| LAYOUT[layout: sidebar + chat]

    LAYOUT --> FILTERS[Фильтр: Новые / Мои / Все]
    FILTERS --> LIST[Список карточек заявок/заказов]

    LIST -->|тап карточку| CARD[Карточка объекта]
    LIST -->|пусто| EMPTY[Нет активных заявок]

    CARD --> TABS{Вкладки}
    TABS --> TAB_C[Клиент: thread + composer]
    TABS --> TAB_E[Исполнитель: thread + composer]
    TABS --> TAB_META[Мета: статус, задачи, файлы]

    TAB_C --> SEND_C[POST .../messages customer_manager]
    TAB_E --> SEND_E[POST .../messages executor_manager]

    CARD --> BTN_PRICE[Диалог «Цена»]
    BTN_PRICE --> POST_QUOTE[POST .../quote]

    CARD --> BTN_PAY[Оплата OK / нет]
    BTN_PAY --> DOM_PAY[PaymentService confirm/reject]

    CARD --> BTN_CLAIM[Взять в работу]
    BTN_CLAIM --> DOM_CLAIM[claim work_tasks]

    SEND_C --> REFRESH[Обновить thread / polling]
    SEND_E --> REFRESH
```

**Сейчас в коде:** реализованы LIST, TAB_C (один канал), BTN_PRICE; FILTERS, TAB_E, BTN_PAY в карточке — целевые.

### 12.3. Макет колонок (десктоп vs мобильный)

```mermaid
flowchart LR
    subgraph desktop[Telegram Desktop — две колонки]
        direction TB
        SB1[Sidebar 280–340px<br/>карточки + бейджи]
        MAIN1[Main: шапка + вкладки<br/>лента + composer]
        SB1 --- MAIN1
    end

    subgraph mobile[Телефон — один экран]
        direction TB
        S1[Экран 1: только список]
        S2[Экран 2: карточка + чат + «Назад»]
        S1 -->|selectApp| S2
        S2 -->|btnBack| S1
    end
```

Прототип `app.js`: на узком экране уже есть `btnBack` для возврата к списку.

### 12.4. Карточка в списке (данные с API)

Целевой JSON элемента inbox (логически):

- `id`, `id_short`, `kind` (`application` | `order`)
- `status`, `status_label`, `work_type`, `topic` (обезличенная тема работы)
- `badges[]`: `needs_price`, `payment_verify`, `unread_client`, `quality`, …
- `last_preview` — текст последнего сообщения **без** `customer_telegram_id`
- `claimed_by_me`, `claim_blocked`

### 12.5. API Mini App (прототип и расширение)

| Метод | Путь (прототип) | Назначение |
|-------|-----------------|------------|
| GET | `/api/manager/applications` | Inbox заявок |
| GET | `/api/manager/applications/{id}/messages` | Лента «клиент» |
| POST | `/api/manager/applications/{id}/messages` | Ответ клиенту → `deliver_to_customer` |
| POST | `/api/manager/applications/{id}/quote` | Цена |
| GET | *(целевой)* `/api/manager/inbox` | Заявки + заказы, фильтры |
| GET/POST | *(целевой)* `/api/manager/orders/{id}/messages?channel=` | Канал исполнителя |
| POST | *(целевой)* `/api/manager/work-tasks/{id}/claim` | Claim |

Авторизация каждого запроса: заголовок **`X-Telegram-Init-Data`** (или `tgWebAppData` в query при статике).

### 12.6. Безопасность Mini App

```mermaid
flowchart LR
    REQ[HTTP запрос Mini App] --> PARSE[parse initData HMAC bot_token]
    PARSE -->|fail| E403[403]
    PARSE --> ROLE{manager?}
    ROLE -->|нет| E403
    ROLE -->|да| RBAC[Проверка application_id / order_id]
    RBAC -->|чужой объект| E404[404 / 403]
    RBAC -->|ok| SVC[Доменный сервис]
```

Менеджер **не** получает через API поля «телефон клиента» по умолчанию; раскрытие — отдельный audited endpoint.

---

## 13. Mini App vs веб в браузере (фиксация выбора MVP)

| Критерий | Mini App (выбрано) | Веб в Chrome (позже) |
|----------|-------------------|----------------------|
| Вход | `initData` из Telegram | Login Widget / сессия |
| Push «клиент написал» | Рядом с кнопкой «Панель» | Нужно не забыть открыть вкладку |
| Деплой | HTTPS + URL в BotFather menu | Отдельный origin |
| Код UI | `webapp/manager_chat/*` | Тот же SPA, другой bootstrap |

На этапе MVP **реализуем только Mini App**; веб — тот же API без приоритета.

---

## 9. Что сознательно не входит в эту схему

- Готовая CRM (Bitrix, amoCRM) как источник истины по заказам — только интеграция через **ваш** API при отдельном решении.
- Прямые чаты менеджер↔клиент и менеджер↔исполнитель вне бота/Helpdesk.
- Внешние групповые чаты как рабочее место менеджера.

---

## 10. Связанные документы

- [03_АРХИТЕКТУРА.md](03_АРХИТЕКТУРА.md) — компоненты, модули backend, deployment  
- [06_БЕЗОПАСНОСТЬ_И_МЕНЕДЖЕР.md](06_БЕЗОПАСНОСТЬ_И_МЕНЕДЖЕР.md) — RBAC, модель «звезда», work_tasks  
- [09_API_И_TELEGRAM.md](09_API_И_TELEGRAM.md) — REST, outbox, FSM  
- [11_ТЕХНИЧЕСКОЕ_ЗАДАНИЕ_TELEGRAM_БОТ.md](11_ТЕХНИЧЕСКОЕ_ЗАДАНИЕ_TELEGRAM_БОТ.md) — ТЗ бота и нюансы прототипа  

---

*Версия 1.1 — добавлены §11 (диаграммы взаимодействия) и §12–§13 (архитектура Mini App); выбор основного UI менеджера — Mini App.*