---
комплект: Биржа интеллектуального труда MVP
версия_комплекта: "2.0"
дата: 25.11.2026
---

# API и Telegram

← [Подбор](08_ПОДБОР_ИСПОЛНИТЕЛЯ.md) · [Оглавление](README.md) · [Инфраструктура →](10_ИНФРАСТРУКТУРА.md)

---

## 9. Контракты API и интеграция бота

### 9.1. Общие соглашения

| Правило | Значение |
|---------|----------|
| Формат | JSON, UTF-8 |
| Идентификаторы | UUID v4 |
| Деньги | Integer, копейки, RUB |
| Время в API | ISO 8601; хранение UTC |
| Ответ | `{ "success", "data", "error": { "code", "message" } }` |
| Версия API | `/api/v1/` |
| HTTP | 200/201/400/401/403/404/409/422/429/500 |

### 9.2. Группы endpoints (обязательный минимум MVP)

| Группа | Методы |
|--------|--------|
| Users | `POST /users/register`, `GET /users/me`, `POST /users/switch-role` |
| Applications | `POST /applications`, `POST …/files`, `POST …/quote`, `POST …/quote/accept` |
| Payments | `POST …/payment-schedules`, `POST /payments/{id}/report-paid`, `POST …/confirm`, `POST …/reject` |
| Orders | `POST /orders/from-application/{id}`, `GET /orders/{id}`, `POST …/transitions`, `POST …/deliver` |
| Matching | `POST /orders/{id}/matching/start`, `POST /executor-offers/{id}/accept`, `POST …/reject` |
| Quality | `POST /orders/{id}/deliverables`, `POST …/quality-checks`, `POST …/revisions` |
| Payouts | `GET /payouts`, `POST /payouts`, `POST /payouts/{id}/confirm` |
| Admin | `GET/PATCH /admin/settings`, `GET /admin/audit` |
| Telegram | `POST /telegram/webhook` |

Бот вызывает **тот же сервисный слой**, что и HTTP.

### 9.3. События и outbox

В одной транзакции: изменение сущности + запись в `notification_outbox`. Worker: `sent` | `failed` | `dead` с exponential backoff.

Типы: `application.created`, `payment.confirmed`, `order.created`, `executor.offer_created`, `work.submitted`, `order.delivered`, `order.closed`, `payout.confirmed`.

### 9.4. Каталог кодов ошибок (`error.code`)

Доменные коды **в дополнение** к HTTP. Клиент (бот) маппит код на текст кнопки/алерта.

| code | HTTP | Когда |
|------|------|-------|
| `UNAUTHORIZED` | 401 | Нет контекста Telegram / webhook |
| `FORBIDDEN` | 403 | RBAC, чужой объект |
| `NOT_FOUND` | 404 | UUID не существует |
| `VALIDATION_ERROR` | 422 | §5.7, неверные поля |
| `INVALID_TRANSITION` | 409 | §5.6, устаревший статус |
| `PAYMENT_ALREADY_CONFIRMED` | 409 | Повторный confirm |
| `TASK_ALREADY_CLAIMED` | 409 | Другой менеджер взял задачу |
| `OFFER_EXPIRED` | 409 | Дедлайн оффера |
| `DELIVERY_GATE_FAILED` | 409 | §5.5 не выполнен |
| `APPLICATION_LIMIT_EXCEEDED` | 422 | 5 неоплаченных заявок |
| `IDEMPOTENCY_REPLAY` | 200/409 | Повтор с тем же ключом — no-op или конфликт тела |
| `RATE_LIMITED` | 429 | §6.4 |
| `INTERNAL_ERROR` | 500 | Неожиданная ошибка |

### 9.5. Примеры JSON (эталон для OpenAPI)

**`POST /api/v1/applications` → 201**

```json
{
  "success": true,
  "data": {
    "application_id": "550e8400-e29b-41d4-a716-446655440000",
    "status": "draft"
  },
  "error": null
}
```

**`POST /api/v1/payments/{id}/confirm`** (заголовок `Idempotency-Key: <uuid>`)

```json
{
  "success": true,
  "data": {
    "payment_id": "...",
    "status": "confirmed",
    "order_id": "...",
    "order_status": "awaiting_executor"
  },
  "error": null
}
```

**Ошибка перехода**

```json
{
  "success": false,
  "data": null,
  "error": {
    "code": "INVALID_TRANSITION",
    "message": "Действие недоступно в статусе quality_review"
  }
}
```

---

## 10. Telegram-интерфейс

### 10.1. Меню по ролям

| Роль | Разделы |
|------|---------|
| Заказчик | Новая заявка, мои заказы, профиль, оплата, **написать менеджеру**, реферал |
| Исполнитель | Предложения, мои заказы, профиль, **написать менеджеру**, пауза, сложности, выплаты |
| Менеджер | Очереди, смена, споры, выплаты |
| Администратор | Параметры, смены, жалобы, отчёты, выплаты |
| Суперпользователь | Роли, журналы, конфигурация |

### 10.2. Сообщения (звезда, §6.5)

Backend: `POST /v1/conversations/{application|order}_id/messages` с телом `{ "text" }`; получатель роли **`manager`** (очередь менеджера / ответ в ЛС). Заказчик **не** может указать `recipient_role=executor` — **403**. Исполнитель **не** может писать заказчику. Outbound к сторонам — шаблоны бота от имени сервиса или ответ менеджера после `claim` задачи.

### 10.2.1. Служебный чат

Карточка: номер заказа/платежа, сумма, дедлайн, кнопки `confirm_payment`, `reject_payment`, `open_order` с коротким токеном в `callback_data` (lookup на backend). Устаревшее сообщение обновляется текстом «уже обработано».

### 10.3. FSM (заказчик, создание заявки)

`work_type` → `discipline` → `topic` → `description` → `deadline` → (`positions`/`parts` если нужно) → `files` → `confirm` → backend `submit_application` → `awaiting_price`.

### 10.4. FSM (исполнитель, оффер)

`offers_list` → карточка оффера (тема, срок, ставка, **без** материалов) → `accept` | `reject` → при accept переход в «Мои заказы» / `in_progress`.

### 10.5. FSM (менеджер, котировка и платёж)

`work_tasks_queue` → `claim` → карточка заявки/заказа → ввод цены / графика → `quote_sent` **или** служебный чат → `confirm_payment` / `reject_payment` по `work_task_id`.

### 10.6. Формат `callback_data`

| Правило | Значение |
|---------|----------|
| Лимит Telegram | ≤ **64 байта** |
| Формат | `v1:{action}:{kind}:{id8}:{sig8}` |
| `kind` | `pay`, `tsk`, `ord`, `off` |
| `id8` | первые 8 hex символов UUID сущности |
| `sig8` | HMAC-SHA256(bot_secret, payload)[:8] |
| Обработка | lookup по полному UUID в БД; неверная подпись → игнор + лог |
| Устарело | статус задачи ≠ ожидаемый → edit message «Уже обработано» |

Пример: `v1:cp:pay:a1b2c3d4:9f8e7d6c` = confirm payment.

### 10.7. Уведомления outbox (минимальный контент)

| Тип | Получатель | Кнопки / действие |
|-----|------------|-------------------|
| `application.created` | manager (очередь) | Открыть задачу |
| `payment.needs_verify` | manager + служебный чат | Confirm / Reject |
| `executor.offer_created` | executor | Accept / Reject |
| `work.submitted` | manager | Открыть проверку |
| `order.delivered` | customer | Скачать файлы (единая выдача) |
| `order.part_delivered` | customer | Скачать **эту** часть; кнопка **«Оплатить главу N+1»** (`open_payment`, `payment_id`) |
| `payment.due_reminder` | customer | «Глава N ещё не оплачена» → `open_payment` |
| `application.inactive_warning` | customer | D−1 до отмены |
| `payout.ready` | administrator | В реестр |

Текст шаблона хранить в `system_settings` или JSON-локалях; в outbox — только ключ шаблона + параметры.

### 10.8. Карточка заказа у заказчика (оплата по частям)

Раздел **«Мои заказы»** → заказ с `requires_parts`. Отображение **без** обязательного чата с менеджером.

| Блок UI | Содержание |
|---------|------------|
| Шапка | `display_number`, тема, общий статус заказа |
| Список частей | Для каждой `order_part`: номер, название, статус (RU), сумма |
| Часть выдана | Бейдж «Скачать» → presigned GET по `work_files` части |
| Часть ждёт оплаты | Сумма ПN, кнопки **«Реквизиты»**, **«Я оплатил»** → `report-paid` на `payments.id` |
| Часть заблокирована | Серый текст: «Сначала оплатите главу N−1» |
| Раздел **«Оплата»** (меню) | Одна строка: **следующий** платёж с `status ∈ {awaiting_payment, rejected}` минимальный `sequence_number` среди незакрытых частей |

**Если заказчик не может оплатить сразу:** кнопки и карточка части **не скрываются**; статус «Ожидает оплаты» держится, пока платёж не `confirmed` или не `cancelled` админом. Уточнения срока — **«Написать менеджеру»** (§6.5), не единственный способ увидеть долг.

Backend: `GET /api/v1/orders/{id}/customer-view` → `parts[]` с `{ part_id, title, status, payment_id?, can_pay, can_download, amount_kopecks }`.

### 10.9. Сводка: чат vs оплата

| Задача | Интерфейс |
|--------|-----------|
| Узнать сумму и оплатить главу 2/3 | **Оплата** / карточка части / outbox после выдачи предыдущей |
| Спорить, перенести срок, уточнить ТЗ | **Написать менеджеру** |
| Исполнитель уточняет ТЗ | **Написать менеджеру** (заказчику бот не ретранслирует) |

---
