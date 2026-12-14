# Статус качества кода и границ модулей

Срез: 14.12.2026, ветка `refactoring`.

## Краткий вывод

Архитектура стала заметно чище: крупные HTTP-модули разделены, файловые маршруты и HTML-страницы вынесены, загрузочный цикл UFS отделён от домена, появились общие контракты и тестируемый UFS-клиент. При этом состояние «полностью чистый код» пока не достигнуто. Ниже зафиксированы фактически выполненные пункты и оставшаяся работа.

## Что уже сделано

- Выделены `bot/manager_files_api.py`, `bot/admin_files_api.py`, `bot/admin_api_deps.py`, `bot/webapp_pages_api.py`.
- Выделены `bot/manager_presenters.py`, `bot/template_api.py`, `bot/file_http.py`, `bot/ufs_client.py`.
- Загрузочный цикл UFS вынесен из `services/file_service/app/domain.py` в `upload_domain.py`; общие помощники — в `domain_common.py` и `domain_jobs.py`. Старые импорты сохранены через реэкспорт.
- Добавлены общие фронтенд-модули `webapp/shared/api-client.js` и `webapp/shared/download.js`.
- Определены контракты `bot/domain_statuses.py`, `bot/domain_errors.py`, `bot/api_errors.py`, `bot/event_contracts.py`, `bot/notification_events.py`, `bot/crm_outbox.py`; контракт outbox описан в `docs/03_АРХИТЕКТУРА.md`.
- Добавлены проверки `scripts/test_admin_files_api.py`, `scripts/test_webapp_pages_api.py`, `scripts/test_ufs_domain_split.py`; новые проверки включены в CI и полный acceptance-скрипт.
- В `bot` и `services/file_service/app` нет маркеров `TODO`/`FIXME`.

## Чек-лист

| Пункт | Статус | Фактическое состояние |
|---|---|---|
| Убрать ненужное | 🟡 Частично | Удалены неиспользуемые импорты и прежний `panel_coalesce.py`. Остаются совместимые реэкспорты и исторические состояния (`quote_sent`, `awaiting_requisites`) — они нужны для чтения старых данных, а не являются мёртвым кодом. |
| Разделить бизнес-логику и API | 🟡 Частично | Сервисы цены, выплат, споров, финансов и чеков уже отделены. Но `bot/webapp_api.py` — 1951 строка, `bot/admin_panel_api.py` — 1479 строк, `bot/storage.py` — 3115 строк. В API-модулях остаются крупные обработчики и оркестрация. |
| Общие фронтенд-компоненты | 🟡 Частично | Есть общие `api-client.js` и `download.js`. При этом `webapp/manager_v2/api.js`, `webapp/manager/app.js`, `webapp/customer/payment/app.js` и `webapp/executor/payments/app.js` сохраняют собственные правила fetch, авторизации и повторов. |
| Контракты событий | ✅ В основном | Определены версионируемые `event_contracts.py`, `notification_events.py`, `crm_outbox.py`; версия схемы и поля outbox описаны в архитектуре. Осталось проверить всех производителей событий и добавить runtime-валидацию там, где сейчас только TypedDict. |
| Упростить сложные функции | 🟡 Частично | Часть обработчиков разделена. По AST-срезу остаётся 31 функция длиной ≥ 80 строк. Крупнейшие: `owner_analytics.product_analytics` — 273, `_marketing_campaign_row` — 224, `marketing_analytics` — 183, `manager_presenters.application_item` — 162, `manager_presenters.order_item` — 161, `storage.confirm_payment` — 155. |
| Унифицировать статусы | 🟡 Частично | Есть `domain_statuses.py` и `status_catalog.py`. При этом в `bot/*.py` остаётся 83 вхождения строковых статусов (`awaiting_payment`, `payment_verification`, `quality_review` и аналогичных) вне центрального каталога. |
| Унифицировать ошибки | 🟡 Частично | Есть `DomainError`, `ErrorCode`, HTTP-проекция `api_errors.py` и общий административный HTTP-клиент. Фактическое покрытие низкое: 12 упоминаний `DomainError`, 6 использований `call_domain` и 508 упоминаний `HTTPException` в `bot`. |
| Тесты и CI | 🟡 Частично | CI и скрипты `scripts/test_*.py` работают, новые модули покрыты проверками. Нет `pyproject.toml`, настроек `ruff`, `pytest`, измерения покрытия и единого запуска локальных проверок. |

## Критерии состояния «чисто»

1. `webapp_api.py` и `admin_panel_api.py` содержат только объявления маршрутов и преобразование запросов/ответов; оркестрация вынесена в сервисы.
2. `storage.py` разделён по границам хранения, либо его доменная часть вынесена в отдельные модули.
3. Все переходы статусов используют `domain_statuses.py`; строковые литералы вне каталога отсутствуют.
4. Доменные сервисы поднимают `DomainError`; `HTTPException` остаётся только в HTTP-адаптерах, формат ошибок единый.
5. Все панели используют общий фронтенд-клиент; дублирующиеся fetch/auth/retry-правила удалены.
6. Нет необоснованных функций длиннее 80 строк; для исключений есть комментарий и тест.
7. Добавлены `pyproject.toml`, `ruff`, `pytest`, coverage и единая команда локальной проверки.

## План до состояния «чисто»

| Этап | Содержание | Ориентир |
|---|---|---|
| 0. Safety net | `pyproject.toml`, `ruff`, `pytest`, coverage, единый скрипт проверок, включение в CI | 1 итерация |
| 1. API и сервисы | Вынести оставшиеся платёжные, заказные, отчётные и файловые обработчики из `webapp_api.py`; уменьшить `admin_panel_api.py` | 2–3 итерации |
| 2. Статусы и ошибки | Заменить строковые статусы, перевести доменные сервисы на `DomainError`, оставить `HTTPException` только на границе HTTP | 1–2 итерации |
| 3. Frontend и сложность | Общий клиент панелей, разбор `owner_analytics` и `manager_presenters`, разделение `storage.py` | 2–3 итерации |

Ориентир по трудозатратам — 5–8 рабочих итераций; календарный срок зависит от объёма проверок и приёмки. Сейчас архитектура «существенно лучше, но не финально чистая».

## Проверки текущего среза

```bash
.venv/bin/python -m compileall -q bot services/file_service/app
PYTHONPATH=. .venv/bin/python scripts/test_api_contract.py
PYTHONPATH=. .venv/bin/python scripts/test_webapp_pages_api.py
PYTHONPATH=. .venv/bin/python scripts/test_admin_files_api.py
PYTHONPATH=. .venv/bin/python scripts/test_ufs_unit.py
PYTHONPATH=. .venv/bin/python scripts/test_ufs_domain_split.py
```

Полный `scripts/run_full_acceptance.sh` требует запущенного UFS на `127.0.0.1:8090`; без него выполняются unit/gateway/ui/static-полосы.
