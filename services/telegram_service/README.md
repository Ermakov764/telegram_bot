# Telegram Service

Сервис получает `message` и `callback_query` через Telegram polling и передаёт их
в подписанный CRM endpoint `/internal/v1/telegram/updates`. Продвижение offset
происходит после подтверждения сохранения события в CRM.

## Состав

| Модуль | Назначение |
|---|---|
| `app.py` | Настройки запуска, блокировка экземпляра, управление сессиями |
| `polling.py` | Получение событий и повторы доставки в CRM |
| `client.py` | HTTP-клиент CRM ingress |
| `signing.py` | Подпись межсервисных запросов |
| `protocol.py` | Контракт входящего события |
| `settings.py` | Собственные переменные окружения |
| `health.py` | Доступность процесса и готовность polling |
| `__main__.py` | Запуск и корректное завершение по SIGTERM |

## Конфигурация

| Переменная | Значение |
|---|---|
| `BOT_TOKEN` | Токен бота |
| `CRM_API_BASE_URL` | Внутренний адрес CRM API |
| `CRM_SERVICE_KEYS_JSON` | Ключ `telegram-service` с областью `telegram.update.ingest` |
| `TELEGRAM_SERVICE_LOCK_PATH` | По умолчанию `data/telegram-service.lock` |
| `TELEGRAM_HEALTH_HOST` | По умолчанию `127.0.0.1`, в контейнере `0.0.0.0` |
| `TELEGRAM_HEALTH_PORT` | По умолчанию `8788` |

Пример ключа приведён в `.env.example`. Секрет должен содержать минимум 32 байта.
API CRM должен содержать тот же ключ в своём реестре. В основном Compose ключ
передаётся сервису из `TELEGRAM_SERVICE_KEYS_JSON`.

## Запуск

Из корня репозитория установите зависимости сервиса в отдельное окружение.

```bash
python3 -m venv .venv-telegram
.venv-telegram/bin/pip install -r services/telegram_service/requirements.txt
.venv-telegram/bin/python -m services.telegram_service
```

Сборка самостоятельного образа использует только каталог сервиса.

```bash
docker build -t telegram-service:local services/telegram_service
docker run --rm --env-file services/telegram_service/.env telegram-service:local
```

Адрес CRM в `.env` контейнера должен быть доступен из контейнера.
Основной `docker-compose.yml` настраивает сеть и адрес CRM автоматически.
Запускайте один polling-экземпляр на токен бота. Блокировка файла действует в пределах
одного хоста и общего каталога, количество реплик ограничивается конфигурацией развёртывания.

## Проверки состояния

`GET /health` возвращает 200, пока работает HTTP-сервер процесса.
`GET /ready` возвращает 200 после успешного polling за последние 90 секунд,
если последняя отправка события в CRM была успешной. До первого polling, при
ошибке передачи в CRM и при длительной недоступности Telegram возвращается 503.
Готовность использует наблюдаемые результаты запросов. При отсутствии новых событий
она не проверяет CRM отдельным запросом.

SIGTERM отменяет polling и закрывает HTTP-сервер, Telegram-сессию и сессию CRM.
Если завершение произошло после записи события в CRM, повтор будет распознан по
`bot_id` и `update_id`.

## Граница ответственности

PostgreSQL, FSM, бизнес-обработчики, права на заявки и фоновая обработка принадлежат CRM.
Сервис устанавливается без пакета `bot`, SQLAlchemy и psycopg. CRM API и CRM dialog worker
нужны для выполнения пользовательских сценариев. Worker доставки обрабатывает исходящую
очередь уведомлений. Интерактивные ответы пока отправляются CRM dialog worker.

При недоступности CRM сервис сохраняет текущий offset и повторяет запрос.
Срок хранения ещё не принятых событий определяется Telegram.
