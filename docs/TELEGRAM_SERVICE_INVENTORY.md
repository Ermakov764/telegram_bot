# Инвентаризация Telegram-слоя для выделения Telegram Service

Статус: черновик для обсуждения. Ветка `refactoring`, коммит `0865968` (15.12.2026).
Охват: шаги 1–2 раздела 12 ТЗ «Выделение Telegram Service» (инвентаризация обработчиков, бизнес-операции и зависимости).

Методика: подсчёт по исходному коду (grep, AST-разбор декораторов `@router.message` / `@router.callback_query`), ручная проверка выборки обработчиков. Цифры относятся к текущему состоянию ветки и могут меняться.

---

## 1. Размер и состав

| Показатель | Значение |
|---|---|
| Пакет `bot/handlers/` | 6 модулей, 5223 строки |
| Message-обработчики в `bot/handlers/` | 68 |
| Callback-обработчики в `bot/handlers/` | 71 |
| Модули, импортирующие aiogram | 58 файлов, 15 130 строк (включая Mini App API, который к боту не относится) |
| Места формирования `callback_data` | 149 |
| FSM-группы (`StatesGroup`) | 15 |
| Вызовы `store.save()` внутри `bot/handlers/` | 31 (во всём `bot/` — 137) |
| Обращения к `store` внутри `bot/handlers/` | 274 строки |
| Прямой SQL/CRM-репозитории внутри `bot/handlers/` | нет (но бизнес-логика вызывается из `bot/*.py` напрямую) |
| Хранилище FSM | `MemoryStorage` (`bot/telegram_runtime.py:20`) |
| Redis в проекте | не используется |

---

## 2. Обработчики по ролям

| Модуль | Роль | Msg / Cb | Строк | Основные операции |
|---|---|---|---|---|
| `handlers/common.py` | все | 6 / 3 | 309 | `/start`, приглашения сотрудников (`staff:claim`), выбор роли (`role:`), смена роли |
| `handlers/customer.py` | заказчик | 29 / 33 | 2814 | мастер заявки (16 шагов), список заявок и заказов, КП и принятие, экран оплаты, чеки, чат с менеджером, приёмка работы, доработка, редактирование заявки, отмена, история |
| `handlers/executor.py` | исполнитель | 12 / 13 | 829 | офферы (принять/отклонить), активные заказы, карточка заказа, материалы и ТЗ, история сдач, сдача работы, чат с менеджером |
| `handlers/manager.py` | менеджер | 17 / 17 | 988 | пул новых заявок, claim, ответ заказчику, цена и этапы, закрытие/отказ, подтверждение оплаты, чат с исполнителем |
| `handlers/lifecycle.py` | заказчик / менеджер | 3 / 4 | 170 | отмена оплаченного заказа, возврат, повторная рассылка офферов |
| `handlers/manager_shift.py` | менеджер | 1 / 1 | 90 | смены — подключается только при `MANAGER_SHIFTS_ENABLED=1` (по умолчанию выключено) |

Дополнительные роутеры вне пакета `handlers/` (подключаются в `handlers/__init__.py`): `executor_payout.py`, `customer_disputes.py`, `executor_difficulty.py`, `manager_stage_specs.py`.

Фоновые и уведомительные модули, которые по ТЗ относятся к Notification Service: `executor_notify.py`, `executor_offers.py`, `order_reminders.py`, `notification_queue.py`, `notification_cards.py`, `notification_access.py`, `manager_delivery.py`, `manager_outbox_delivery.py`, `payment_receipt_delivery.py`.

---

## 3. Бизнес-операции, которые Telegram вызывает напрямую

Операции вызываются из обработчиков через `store` и сервисные модули. Колонка «/api/v1» показывает, есть ли покрытие в существующем контракте.

### 3.1. Есть в `/api/v1` (нужна адаптация клиента)

| Операция в боте | Эндпоинт `/api/v1` |
|---|---|
| создание заявки | `POST /applications` (создаёт и сразу отправляет, см. 3.2) |
| КП / цена | `POST /applications/{id}/quote` |
| принятие КП заказчиком | `POST /applications/{id}/quote/accept` |
| этапы оплаты | `POST /applications/{id}/payment-schedules` |
| реквизиты | `POST /payments/{id}/send-requisites` |
| чек оплаты | `POST /payments/{id}/receipts`, `PUT /payments/{id}/receipts/{receipt_id}` |
| «я оплатил» | `POST /payments/{id}/report-paid` |
| подтверждение / отказ оплаты | `POST /payments/{id}/confirm`, `POST /payments/{id}/reject` |
| создание заказа | `POST /orders/from-application/{application_id}` |
| статус заказа, история | `GET /orders/{id}`, `GET /orders/{id}/history`, `POST /orders/{id}/transitions` |
| принятие / отклонение оффера исполнителем | `POST /executor-offers/{id}/accept`, `POST /executor-offers/{id}/reject` |
| сдача работы | `POST /orders/{id}/deliverables`, `POST /orders/{id}/quality-checks` |
| доработка | `POST /orders/{id}/revisions` |
| передача на заказчика | `POST /orders/{id}/deliver` |
| выплаты | `GET /orders/{id}/payout`, `POST /payouts`, `POST /payouts/{id}/receipts`, `POST /payouts/{id}/confirm` |

### 3.2. Нет в `/api/v1` (нужно добавить версионируемые команды)

| Группа | Операции из бота | Примечание |
|---|---|---|
| Черновики заявки | `create_application` (черновик), `submit_application`, редактирование полей по шагам | `POST /applications` принимает полную заявку и сразу отправляет; пошагового черновика нет |
| Редактирование заявки заказчиком | `customer_can_edit_application`, `touch_application_after_customer_edit` | нет `PATCH`, есть только до `awaiting_price` |
| Отмена и возврат | `request_order_cancel`, `decline_cancel_request`, `cancel_paid_order`, `complete_refund` | ни одного эндпоинта |
| Споры | `customer_disputes.py`, `resolve_dispute` | ни одного эндпоинта |
| Переписка | `add_executor_message`, `push_customer_message`, `mark_executor_messages_read`, `mark_customer_read`, `executor_conversation_for`, `executor_unread_messages`, `customer_unread_total` | ни одного эндпоинта чата |
| Пул и назначение менеджера | `claim_application`, `manager_new_pool_applications`, `manager_in_progress_items`, `manager_may_act_on_application`, `set_quoted`, `terminalize_application`, `terminalize_order` | в `/api/v1` нет; менеджерская панель работает через `webapp_api.py` |
| Списки исполнителя | `pending_offers_for_executor`, `executor_orders`, `executor_unseen_offers`, `mark_executor_offers_seen`, `executor_paused` | нет списков офферов и заказов |
| Готовность исполнителя | `store.executor_paused` (кнопка «⏸ Пауза предложений», `executor_difficulty.py:toggle_pause`) | влияет на подбор исполнителей — бизнес-правило, которое сейчас меняет сам бот |
| Запрос на переназначение | `difficulty:open` (`executor_difficulty.py`) | решение о переназначении принимает менеджер; запрос надо отправлять в CRM |
| Роли | `store.get_role`, `store.set_role` (`handlers/common.py:173`) | выбор роли в боте; допуск — по allow-листам из `.env` |
| Списки заказчика | `customer_applications`, `active_customer_applications`, `submitted_customer_applications`, `customer_orders_active` | `GET /applications` есть; списка заказов (`GET /orders`) нет |

### 3.3. Состояние, которое не должно быть в CRM (уходит в Session Manager)

Это идентификаторы сообщений Telegram и курсоры интерфейса. Сейчас они лежат в `store` рядом с бизнес-данными:

- `get/set/clear_customer_apps_list_mid`, `*_pick_app_mid`, `*_menu_anchor`, `*_chat_panel`, `*_chat_hint`, `*_active_dialog`;
- `pop_customer_nav_orphan`, `inbox_row_by_msg_id`, `purge_orphan_inbox_messages`;
- `draft_cleanup_ids`, `att_step_msg_id`, `draft_track_msg`, `chat_track_msg` (служебные id сообщений мастера и чата).

Счётчики непрочитанного относятся к CRM (read model), а id сообщений Telegram — к Session Manager.

### 3.4. Поиск объекта по префиксу из callback-data

`find_by_id_prefix` (`bot/storage.py:2618`) и `find_order_by_id_prefix` (`storage.py:1581`) возвращают первое совпадение по префиксу ID. Проверка уникальности не делается. Права проверяются уже после разрешения объекта, поэтому это в первую очередь риск выбора не того объекта, а не обход авторизации. Целевое решение: в callback передавать полный ID (или непрозрачный токен, связанный с объектом в CRM) и разрешать его в CRM API.

---

## 4. Найденные препятствия

### 4.1. Нет отдельного CRM Core: CRM и бот в одном процессе

`bot/app.py` запускает в одном процессе polling, Mini App-сервер (`webapp_api.py` с `/api/v1`), фоновые циклы и держит состояние CRM в памяти (`store`). Два процесса с собственными копиями `store` разойдутся, поэтому Telegram Service нельзя выделить, пока CRM Core не станет отдельным процессом-владельцем состояния.

### 4.2. Перезапуск бота останавливает веб-панели и API

В `bot/app.py` `mini_app_server()` и `run_polling(...)` стоят в одном контексте. Остановка бота останавливает и `/api/v1`, и панели менеджера. Это прямое нарушение раздела 9 ТЗ.

### 4.3. Нет межсервисной аутентификации

`/api/v1` принимает только данные Telegram Mini App (`initData`) или dev-заголовки (`bot/contract_api.py:59`, функция `api_actor`). Сервисного токена и передачи фактического пользователя от Telegram Service нет. Dev-заголовки в production отключены: функции в `webapp_auth.py` проверяют `settings.webapp_production`. Это хорошо.

### 4.4. FSM в памяти, Redis не используется

`MemoryStorage` теряет все диалоги при перезапуске. Часть данных мастера заявки живёт только в FSM: `app_id`, `draft_date`, `draft_deadline`, `draft_editing`, `payment_app_id`, `difficulty_order`. Восстановить сценарий после перезапуска сейчас нельзя.

### 4.5. Роли и допуск решаются в боте

`role_allowed` (`handlers/common.py:31`) проверяет `settings.executor_ids()` и `settings.manager_ids()`. `pick_role` (`common.py:154`) пишет роль в `store.set_role`. По разделу 10 ТЗ полномочия должны проверяться в CRM Core.

### 4.6. Файлы: оригиналы уходят через Telegram

- `_send_executor_file` (`handlers/executor.py:412`) отправляет материалы ТЗ, версии работ и вложения чата через `send_document(file_id)`. Политики ссылок с проверкой полномочий для этих файлов нет. Это расходится с разделом 7 ТЗ («не отправлять оригиналы конфиденциальных документов в Telegram без политики доступа»).
- Для уведомлений о файлах UFS уже сделаны подписанные ссылки (`notification_queue.py`, `file_download_token.py`), но пользовательские сценарии исполнителя этим путём не пользуются.

### 4.7. Авторизация распределена по обработчикам

Единого слоя проверки прав нет. Используются разные способы: `_is_manager` + `store.manager_may_act_on_application`, `_executor_order(uid, ...)`, `app.customer_telegram_id != uid`, `_deny_unless_customer`.

Проверка по AST: 71 callback-обработчик, из них 35 разбирают id из callback-data и не содержат явного маркера проверки. Это кандидаты, а не подтверждённые дыры. Ручная проверка 11 функций (8 из списка AST и 3 связанных: `reply_start_by_customer`, `_enter_chat_room`, `_terminalize_from_callback`) показала, что проверки есть, но выполнены разными средствами. Подтверждённых обходов в этой выборке не найдено. Оставшиеся 27 кандидатов из списка AST не проверялись вручную: это работа следующего шага.

### 4.8. Телеметрия

`owner_events.record_product_event` (`bot/owner_events.py:468`) уже пишет `event_id`, `schema_version`, `occurred_at`, `session_id`, `attempt_id` — это близко к ТЗ раздела 8. Расхождения:

- `origin` захардкожен как `miniapp`, `surface` — как `telegram_miniapp` (строки ~498–503). Для бота нужен `source=telegram_bot`.
- События пишутся в общий `store`, а не в отдельный поток телеметрии.
- Фильтрация `properties` (`_bounded_properties`) не проверялась на отсутствие текстов переписок, токенов и реквизитов — это нужно проверить отдельно.

### 4.9. Polling только в одном экземпляре

`_single_instance_lock` (`bot/app.py`, файл `data/.bot.lock`) защищает от второго экземпляра только на одном хосте. Для развёртывания на нескольких серверах нужна внешняя блокировка (например, advisory lock PostgreSQL) или гарантия одного экземпляра.

### 4.10. Наблюдаемость

- Логи: обычный `logging.basicConfig` (`bot/app.py:17`), не JSON.
- `request_id` / `trace_id`: нет (встречается только в `audit.py` как поле бизнес-аудита).
- Health-check: есть `/health` только в админском API (`admin_panel_api.py:156`), для Telegram-слоя нет ни health, ни readiness.
- Метрики Telegram-слоя (входящие обновления, ошибки, задержки CRM API, ошибки Telegram API, Redis) отсутствуют.

### 4.11. Что уже соответствует ТЗ

- Форумов в коде нет.
- Смены выключены по умолчанию (`MANAGER_SHIFTS_ENABLED=0`) и не возвращаются.
- Очередь уведомлений одна (`notification_queue.py`), вторую не создаём.
- Дев-обход авторизации в production отключён.

---

## 5. Сопоставление модулей ТЗ с текущим кодом

| Модуль ТЗ | Текущий код | Статус |
|---|---|---|
| Update Handler | `telegram_runtime.py` (aiogram `Dispatcher`) | есть, в одном процессе с CRM |
| Command Handler | `handlers/common.py` (`/start`), `handlers/lifecycle.py` (отмена, возврат) | есть, распределено |
| Callback Handler | 71 callback-обработчик | есть, авторизация ad hoc (4.7) |
| Menu Builder | `menu_kb.py`, `reply_menu.py`, `keyboards.py` | есть, но читает `store` напрямую |
| Screen Renderer | `application_details.py`, `customer_history_view.py`, `ui_compact.py` | есть, часть рендеринга внутри CRM-слоя |
| FSM | `states.py` (15 групп), `MemoryStorage` | есть, не переживает перезапуск |
| Session Manager | нет | отсутствует (сейчас состояние в `store`, см. 3.3) |
| CRM Client | нет | отсутствует, вызовы `store` напрямую (274 строки) |
| File Adapter | `application_attachments.py`, `draft_attachments_step.py`, `media_group_buffer.py`, `material_upload_service.py` | частично, UFS не единственный источник правды (4.6) |
| Chat Adapter | `customer_messaging.py`, `manager_chat.py`, `executor_dialogue.py`, `customer_chat_panel.py` | есть, работает с `store` |
| Mini App Launcher | 6 мест с `WebAppInfo` | есть |
| Deep Link Handler | `common.py` (`staff_` payload), `owner_events.resolve_start` | частично |
| Telemetry Adapter | `owner_events.track_product_event`, `_track_product` в `customer.py` | есть, формат почти по ТЗ (4.8) |
| Telegram API Client | `bot_client.py`, `telegram_pace.py`, aiogram `Bot` | есть |
| Error Handler | отдельного модуля нет; `classify_delivery_error` в `notification_queue.py` | частично, для отправки уведомлений |
| Health Check | только `/health` в админском API | отсутствует для бота |

---

## 6. Функциональность по ролям: текущее состояние

Колонка «Где в коде» показывает обработчик. Колонка «Статус» — что нужно сделать для выделения.

### Заказчик

| Функция (ТЗ п. 3) | Где в коде | Статус |
|---|---|---|
| Главное меню | `menu_kb.py`, `reply_menu.py` | переносится как есть |
| Пошаговое оформление заявки | `customer.py`, `draft_wizard.py`, `NewApplication` | черновик в `store`, нужны draft-эндпоинты CRM |
| Выбор категории работы | `wt:` callbacks | переносится |
| Ввод требований и сроков | `parts:`, `draft:` callbacks | переносится, часть данных в FSM |
| Прикрепление материалов | `draft_attachments_step.py`, `application_attachments.py` | через File Adapter |
| Продолжение незавершённой заявки | `recover_draft_callback` | нужен черновик в CRM, иначе теряется после перезапуска |
| Просмотр заявок и заказов | `customer_apps_list.py`, `customer_orders_list.py` | нужны списки в CRM |
| КП | `customer_acceptance.py`, `customer_accept_quote` | переносится |
| Этапы оплаты | `customer_payment_view.py`, `customer_payments_navigation` | переносится |
| Страница оплаты | `customer_payment_webapp.py` (`cust:pay`) | переносится |
| Отправка чеков | `PaymentReceipt`, `customer_pay_reported` | через File Adapter и `/api/v1` |
| Переписка с менеджером | `CustomerChatRoom`, `customer_messaging.py` | нужен chat-API в CRM |
| Результаты работы | `customer_work_files`, `customer_work_file` | через защищённые ссылки UFS |
| Подтверждение выполнения | `customer_accept_work` | переносится |
| Запрос доработки | `customer_request_revision` | переносится |
| Обращения по спорным ситуациям | `customer_disputes.py` | нужен API споров |
| Запрос отмены заказа | `CancelRequest`, `lifecycle.py` | нужен API отмены |
| История заказов | `customer_history_view.py` | нужен список в CRM |

### Исполнитель

| Функция (ТЗ п. 3) | Где в коде | Статус |
|---|---|---|
| Просмотр доступных предложений | `executor_offers.py`, `exec:offer` | нужен список офферов в CRM |
| Принятие или отклонение | `accept_executor_offer`, `reject_executor_offer` | есть в `/api/v1` |
| Просмотр активных заказов | `exec:orders`, `executor_orders` | нужен список в CRM |
| ТЗ и его версии | `exec:materials`, `exec:versions` | файлы через UFS-ссылки (4.6) |
| Получение материалов | `exec:file`, `_send_executor_file` | сейчас через Telegram file_id (4.6) |
| Переписка с менеджером | `executor_dialogue.py`, `ExecutorChat` | нужен chat-API в CRM |
| Загрузка результатов | `exec:submit`, `start_submission` | через File Adapter |
| Отправка работы на проверку | `submit_executor_work` | есть в `/api/v1` (deliverables) |
| Замечания | `executor_notify.py` (review notes) | Notification Service |
| Передача доработанной версии | `exec:submit` при статусе revision | есть в `/api/v1` (revisions) |
| Вознаграждения и выплаты | `executor_payout.py`, `payexec:` | есть в `/api/v1` (payouts) |
| Готовность принимать предложения | `⏸ Пауза предложений`, `executor_difficulty.toggle_pause` | нужна команда в CRM (3.2), сейчас бот меняет `executor_paused` сам |

---

## 7. Предлагаемый порядок работ

Фазы идут по зависимостям. Фазы 1 и 2 — критический путь: без них выделить Telegram Service нельзя.

**Фаза 0. Защита поведения (без изменения архитектуры).**
- Регрессионные тесты на текущие сценарии по ролям через aiogram-тестирование (сообщения, кнопки, переходы FSM).
- Эталонные снимки текстов и клавиатур для каждой роли: после переноса они должны совпадать.

**Фаза 1. CRM Core как отдельный процесс.**
- Вынести `/api/v1` и внутренний API в процесс-владелец состояния.
- Отделить Mini App-сервер от процесса бота (4.2).
- Межсервисная аутентификация: сервисный токен и подписанный заголовок с фактическим пользователем (`X-Acting-User-Id`) и сроком действия. CRM Core проверяет актуальность роли и принадлежность объекта сам.

**Фаза 2. CRM API Client и недостающие команды.**
- Типизированный клиент в Telegram Service.
- Добавить команды из раздела 3.2 в версионируемый API (`/api/v2` или `/api/v1/…` с новыми маршрутами).
- Идемпотентность (`Idempotency-Key`), версии (`expected_version`), безопасная обработка неизвестного результата.

**Фаза 3. Перенос сценариев по ролям.**
- Порядок: заказчик → исполнитель → менеджер → администратор и суперпользователь.
- Для каждой роли: перенос, регрессионные тесты, сравнение с эталонными снимками.

**Фаза 4. Состояние.**
- FSM: `RedisStorage` (или хранение в PostgreSQL, если Redis не разрешён).
- Черновики и незавершённые сдачи — в CRM.
- Session Manager для идентификаторов сообщений и курсоров (3.3).
- Восстановление сценария после перезапуска и при потере Redis.

**Фаза 5. Файлы и телеметрия.**
- File Adapter через UFS: антивирус, карантин, подписанные ссылки.
- Политика для чувствительных файлов исполнителя (4.6).
- Телеметрия: `source=telegram_bot`, фильтрация текстов и реквизитов, сверка с CRM.

**Фаза 6. Наблюдаемость и отказоустойчивость.**
- JSON-логи, `request_id` и `trace_id`, health/readiness, метрики из раздела 11 ТЗ.
- Единая блокировка polling для нескольких хостов (4.9).
- Централизованная обработка `retry_after` и таймаутов.

**Фаза 7. Notification Service.** Выделение модулей из раздела 2 в отдельный сервис. Очередь не дублируется.

---

## 8. Вопросы, которые нужно решить до фазы 1

1. **Текст ТЗ.** Раздел 12 обрывается на пункте 6 («Отделить хранение врем…»). Нужны пункты 6–12 полностью.
2. **Redis.** Разрешено ли разворачивать Redis для FSM и кеша? Если нет — FSM переносится в PostgreSQL.
3. **Схема межсервисной аутентификации.** Предлагается HMAC-подпись запросов с сервисным ключом, временной меткой и идентификатором фактического пользователя. Альтернатива — mTLS. Выбрать нужно до фазы 1.
4. **Развёртывание.** Сервисы на одном хосте (docker-compose) или на разных? От этого зависит блокировка polling (4.9) и сетевые настройки.
5. **Политика файлов исполнителя.** Оставить отправку оригиналов через Telegram для материалов ТЗ или перевести на защищённые ссылки UFS (4.6)?
6. **Порядок.** Начинаем с фазы 0 (тесты и эталонные снимки) — это не меняет поведение и даёт страховку для остальных фаз.
