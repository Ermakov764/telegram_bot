# Статус качества кода и границ модулей

Срез: 14.12.2026, ветка `refactoring`.

## Краткий вывод

Архитектура стала заметно чище: крупные HTTP-модули разделены, файловые маршруты и HTML-страницы вынесены, загрузочный цикл UFS отделён от домена, появились общие контракты и тестируемый UFS-клиент. При этом состояние «полностью чистый код» пока не достигнуто. Ниже зафиксированы фактически выполненные пункты и оставшаяся работа.

## Что уже сделано

- Добавлен quality gate: `pyproject.toml`, `ruff` (F-правила), `pytest`, `pytest-cov`, `scripts/run_quality.sh`; шаг проверки включён в CI. Текущее покрытие `tests/` — около 18% (smoke-контракты и импорт границ).
- Выделены `bot/manager_files_api.py`, `bot/admin_files_api.py`, `bot/admin_api_deps.py`, `bot/webapp_pages_api.py`.
- Выделены `bot/manager_presenters.py`, `bot/template_api.py`, `bot/file_http.py`, `bot/ufs_client.py`.
- Клиентские маршруты Mini App вынесены из `webapp_api.py` в `bot/webapp_customer_api.py`; `webapp_api.py` сократился с 1951 до 1747 строк.
- `manager_presenters.application_item`/`order_item` разбиты на field-builder-хелперы (максимум 54/52 строки вместо 162/161).
- `owner_analytics.product_analytics`, `_marketing_campaign_row`, `marketing_analytics` разбиты на агрегаторы воронки, кнопок, ошибок, платформ, версий, фидбека, таймингов и маркетинговых метрик.
- `manager_panel.row_projection`, `manager_chat.deliver_attachments_batch`/`deliver_attachment_to_customer`, `storage.confirm_payment`/`_load`/`save`/`terminalize_order` разбиты на helper-функции; в этих модулях больше нет функций длиннее 80 строк.
- Загрузочный цикл UFS вынесен из `services/file_service/app/domain.py` в `upload_domain.py`; общие помощники — в `domain_common.py` и `domain_jobs.py`. Старые импорты сохранены через реэкспорт.
- Добавлены общие фронтенд-модули `webapp/shared/api-client.js` и `webapp/shared/download.js`.
- Определены контракты `bot/domain_statuses.py`, `bot/domain_errors.py`, `bot/api_errors.py`, `bot/event_contracts.py`, `bot/notification_events.py`, `bot/crm_outbox.py`; контракт outbox описан в `docs/03_АРХИТЕКТУРА.md`.
- В очередях и карточках менеджера, `owner_analytics`, `webapp_manager_actions` и `contract_api` строковые статусы заменены на `ApplicationStatus`/`OrderStatus`.
- Добавлены проверки `scripts/test_admin_files_api.py`, `scripts/test_webapp_pages_api.py`, `scripts/test_ufs_domain_split.py`; новые проверки включены в CI и полный acceptance-скрипт.
- В `bot` и `services/file_service/app` нет маркеров `TODO`/`FIXME`; `ruff check` проходит без ошибок.

## Чек-лист

| Пункт | Статус | Фактическое состояние |
|---|---|---|
| Убрать ненужное | ✅ | `ruff` с F-правилами проходит без ошибок. Удалены неиспользуемые импорты, исправлена реальная ошибка `F821` (`InlineKeyboardMarkup`), восстановлены нужные реэкспорты. Исторические статусы (`quote_sent`, `awaiting_requisites`) сохранены для чтения старых данных. |
| Разделить бизнес-логику и API | 🟡 Частично | Сервисы цены, выплат, споров, финансов и чеков отделены. `webapp_api.py` — 1747 строк (было 1951), клиентские маршруты вынесены в `webapp_customer_api.py`. `admin_panel_api.py` — 1478 строк, `storage.py` — 3374 строки (вырос из-за выделенных helper-функций). Заказные и платёжные обработчики в `webapp_api.py` ещё остаются. |
| Общие фронтенд-компоненты | 🟡 Частично | Есть общие `api-client.js` и `download.js`, их используют админка и владелец. `webapp/manager_v2/api.js`, `webapp/manager/app.js`, `webapp/customer/payment/app.js` и `webapp/executor/payments/app.js` сохраняют собственные правила fetch, авторизации и повторов. |
| Контракты событий | ✅ В основном | Определены версионируемые `event_contracts.py`, `notification_events.py`, `crm_outbox.py`; версия схемы и поля outbox описаны в архитектуре. Осталось проверить всех производителей событий и добавить runtime-валидацию там, где сейчас только TypedDict. |
| Упростить сложные функции | 🟡 Частично | По AST-срезу остаётся 29 функций длиной ≥ 80 строк (было 31, верхняя граница снизилась с 273 до 140). Крупнейшие: `handlers/customer.draft_navigation` — 140, `file_service/backup.pg_restore_rehearsal` — 129, `upload_domain.complete_upload` — 126, `admin_panel_list.finance_operations` — 124, `file_service/domain.run_maintenance_job` — 119. `manager_presenters`, `owner_analytics`, `manager_panel`, `manager_chat` и ключевые методы `storage` уже разбиты. |
| Унифицировать статусы | 🟡 Частично | Есть `domain_statuses.py` и `status_catalog.py`. В очередях, карточках менеджера, `owner_analytics`, `webapp_manager_actions` и `contract_api` используются enum-константы. В `bot/*.py` остаётся около 125 сравнений `.status` со строковыми литералами и 55 присваиваний; часть из них — UI-статусы строк, режимы и совместимость. |
| Унифицировать ошибки | 🟡 Частично | Есть `DomainError`, `ErrorCode`, HTTP-проекция `api_errors.py` и общий административный HTTP-клиент. Фактическое покрытие низкое: 12 упоминаний `DomainError`, 6 использований `call_domain` и 508 упоминаний `HTTPException` в `bot`; `manager_delivery_service` и `manager_finance_service` всё ещё поднимают HTTP-ошибки. |
| Тесты и CI | ✅ | Добавлены `pyproject.toml`, настройки `ruff`, `pytest`, `pytest-cov`, `scripts/run_quality.sh`; CI запускает ruff и pytest. Текущее покрытие `tests/` — около 18%; полный acceptance и профильные скрипты проходят. |

## Критерии состояния «чисто»

1. `webapp_api.py` и `admin_panel_api.py` содержат только объявления маршрутов и преобразование запросов/ответов; оркестрация вынесена в сервисы.
2. `storage.py` разделён по границам хранения, либо его доменная часть вынесена в отдельные модули.
3. Все переходы статусов используют `domain_statuses.py`; строковые литералы вне каталога отсутствуют.
4. Доменные сервисы поднимают `DomainError`; `HTTPException` остаётся только в HTTP-адаптерах, формат ошибок единый.
5. Все панели используют общий фронтенд-клиент; дублирующиеся fetch/auth/retry-правила удалены.
6. Нет необоснованных функций длиннее 80 строк; для исключений есть комментарий и тест.
7. Добавлены `pyproject.toml`, `ruff`, `pytest`, coverage и единая команда локальной проверки.

## План до состояния «чисто»

| Этап | Содержание | Статус |
|---|---|---|
| 0. Safety net | `pyproject.toml`, `ruff`, `pytest`, coverage, единый скрипт проверок, включение в CI | ✅ Выполнено |
| 1. API и сервисы | Вынести клиентские и часть заказных/платёжных обработчиков из `webapp_api.py`; уменьшить `admin_panel_api.py` | 🟡 Клиентские маршруты вынесены, заказные и платёжные остаются |
| 2. Статусы и ошибки | Заменить строковые статусы, перевести доменные сервисы на `DomainError`, оставить `HTTPException` только на границе HTTP | 🟡 Статусы частично унифицированы; `DomainError` пока покрывает заказы |
| 3. Frontend и сложность | Общий клиент панелей, разбор `owner_analytics`, `manager_presenters`, `manager_panel`, `manager_chat`, `storage` | 🟡 Крупные backend-функции разбиты; frontend-клиент не объединён |

Ориентир по трудозатратам — 5–8 рабочих итераций; календарный срок зависит от объёма проверок и приёмки. Сейчас архитектура «существенно лучше, но не финально чистая»: инфраструктура качества и крупные backend-разбиения сделаны, остаются frontend-клиент, оставшиеся API-обработчики, строковые статусы и `HTTPException` в сервисах.

## Проверки текущего среза

```bash
./scripts/run_quality.sh
PYTHONPATH=. .venv/bin/python scripts/test_api_contract.py
PYTHONPATH=. .venv/bin/python scripts/test_webapp_pages_api.py
PYTHONPATH=. .venv/bin/python scripts/test_admin_files_api.py
PYTHONPATH=. .venv/bin/python scripts/test_ufs_unit.py
PYTHONPATH=. .venv/bin/python scripts/test_ufs_domain_split.py
PYTHONPATH=. .venv/bin/python scripts/test_owner_analytics_v2.py
PYTHONPATH=. .venv/bin/python scripts/test_staged_payment_entrypoints.py
```

Полный `scripts/run_full_acceptance.sh` требует запущенного UFS на `127.0.0.1:8090`; без него выполняются unit/gateway/ui/static-полосы.
