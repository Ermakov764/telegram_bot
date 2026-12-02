# Telegram-бот «Биржа интеллектуального труда» (MVP / прототип)

Прототип бота заказчика и менеджера с **Mini App панелью**, очередью `work_tasks`, заявками и **заказами** после оплаты. Данные в **`data/store.json`** (без PostgreSQL в этом репозитории).

Полная спецификация продукта — в каталоге **[`docs/`](docs/README.md)** (Markdown, без Word).

---

## Требования

| Что | Версия / примечание |
|-----|---------------------|
| Python | **3.11+** (протестировано на 3.12) |
| Telegram | токен бота от [@BotFather](https://t.me/BotFather) |
| HTTPS (Mini App) | ngrok / cloudflared или VPS с TLS |
| ОС | Linux / macOS / WSL |

---

## Быстрый старт (5 минут)

```bash
git clone https://github.com/Ermakov764/telegram_bot.git
cd telegram_bot

python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env
# Отредактируйте .env — минимум BOT_TOKEN и MANAGER_TELEGRAM_IDS (см. ниже)

python -m bot
```

1. В Telegram: `/start` → выберите роль **Заказчик** или **Менеджер**.
2. Заказчик: **Новая заявка** → отправить → ждёт цену / оплату.
3. Менеджер: **📱 Панель** (если настроен `WEBAPP_PUBLIC_URL`) или меню бота «Новые заявки».

При первом запуске создаётся пустой `data/store.json` (или используется локальная копия, если файл уже есть).

---

## Переменные `.env` (минимум)

| Переменная | Обязательно | Описание |
|------------|-------------|----------|
| `BOT_TOKEN` | да | Токен бота |
| `MANAGER_TELEGRAM_IDS` | да* | Telegram user id менеджеров через запятую |
| `MANAGER_FORUM_CHAT_ID` | нет | Супергруппа с **Topics** — чат менеджеров |
| `WEBAPP_LISTEN` | нет | `1` — API Mini App вместе с ботом (по умолчанию **1**) |
| `WEBAPP_PORT` | нет | Порт API, по умолчанию **8787** |
| `WEBAPP_PUBLIC_URL` | для Web App | Публичный HTTPS **без** слэша в конце |
| `WEBAPP_DEV_BYPASS` | отладка | `1` — панель в браузере с `X-Dev-Manager-Id` |
| `WEBAPP_NGROK_AUTO` | ngrok | `1` — подтянуть URL с localhost:4040 |

\* Без менеджера тестировать сценарии менеджера нельзя.

Пример:

```env
BOT_TOKEN=7123456789:AAHxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
MANAGER_TELEGRAM_IDS=123456789
WEBAPP_LISTEN=1
```

Узнать свой Telegram id: [@userinfobot](https://t.me/userinfobot).

---

## Mini App менеджера

API и статика: `http://127.0.0.1:8787` (при `WEBAPP_LISTEN=1`).

### Вариант A — только бот (без Web App)

Не задавайте `WEBAPP_PUBLIC_URL`. Менеджер работает через кнопки в Telegram; форум — через `MANAGER_FORUM_CHAT_ID`.

### Вариант B — Web App + туннель

**Терминал 1** — бот:

```bash
source .venv/bin/activate
python -m bot
```

**Терминал 2** — туннель (один из способов):

```bash
# ngrok (нужен NGROK_AUTHTOKEN в .env):
sh scripts/miniapp_tunnel_ngrok.sh

# или cloudflared (при VPN см. README в scripts):
TUNNEL_PROTOCOL=http2 sh scripts/miniapp_tunnel_vpn_bypass.sh
```

Скопируйте HTTPS URL в `.env` как `WEBAPP_PUBLIC_URL`, перезапустите бота. В менеджере появится **📱 Панель**.

### Локальная отладка без Telegram

```env
WEBAPP_DEV_BYPASS=1
```

Браузер: `http://127.0.0.1:8787` + расширение ModHeader или curl с заголовком  
`X-Dev-Manager-Id: <ваш telegram id>`.

### Оплата — доработки

- Статус **«на проверке оплаты»** при открытом `payment_verify`.
- Панель: фильтры **Проверить чек** / **Ждём перевод** / **Выставить оплату**; полоса чека с суммой и превью.
- Котировка из чата при `WEBAPP_PUBLIC_URL` → подсказка открыть **Форма оплаты** в панели.
- Шаблон реквизитов: `PAYMENT_REQUISITES_TEMPLATE` в `.env`.
- Тесты: `python3 scripts/test_payment_flow.py`, `python3 scripts/test_payment_improvements.py`.

### Mini App оплаты (заказчик)

При настроенном `WEBAPP_PUBLIC_URL` у заказчика на заявке в статусе **ожидает оплаты** — кнопка **💳 Оплатить**:

`{WEBAPP_PUBLIC_URL}/customer/payment?app=<application_id>`

На экране: сумма, реквизиты (менеджер вводит вместе с ценой в панели), обязательный чек, отправка на проверку. Без HTTPS остаётся сценарий в чате (реквизиты + «Я оплатил»).

Отладка в браузере: `WEBAPP_DEV_BYPASS=1` и заголовок `X-Dev-Customer-Id` (роль **Заказчик** в боте).

---

## Логика в этом прототипе

| Сущность | Кратко |
|----------|--------|
| **Заявка** | До подтверждения оплаты: цена, чек, отказ / завершение на ранних статусах |
| **Заказ** | После **подтверждения оплаты** — автоматически `matching/start` и в MVP сразу **в работе** (stub `executor_accepted`); закреплён за тем же менеджером |
| **Панель** | **Заявки ↔ Заказы**; у заказов: **На проверку → Выдать → Закрыть** (кнопки «В работу» нет — старт автоматический), **архив** |
| **Заказчик** | Активные **заявки**; **закрытые только заказы** (архив заявок в UI нет) |

Детали статусов: [`docs/05_ЖИЗНЕННЫЙ_ЦИКЛ.md`](docs/05_ЖИЗНЕННЫЙ_ЦИКЛ.md), бот-ТЗ: [`docs/11_ТЕХНИЧЕСКОЕ_ЗАДАНИЕ_TELEGRAM_БОТ.md`](docs/11_ТЕХНИЧЕСКОЕ_ЗАДАНИЕ_TELEGRAM_БОТ.md).

---

## Forum Topics (альтернатива / дополнение)

1. Супергруппа с включёнными **Темами**.
2. Бот — админ (управление темами, отправка сообщений).
3. В [@BotFather](https://t.me/BotFather) для бота: **Group Privacy → Turn off**.
4. `MANAGER_FORUM_CHAT_ID=-100xxxxxxxxxx`

Новая заявка → карточка в «Общее», переписка в теме заявки.

---

## Структура репозитория

```text
telegram_bot/
  bot/                 # Aiogram 3: handlers, storage, API Mini App
  webapp/manager/      # Панель менеджера (HTML/JS/CSS)
  docs/                # Техническая документация MVP (Markdown)
  data/                # store.json (в git не коммитится)
  scripts/             # Туннели ngrok / cloudflared
  requirements.txt
  .env.example
```

---

## Полезные команды

```bash
# Проверка синтаксиса
python -m compileall bot

# Статус туннеля / URL (если настроены скрипты)
sh scripts/miniapp_status.sh
```

---

## Документация

| Раздел | Файл |
|--------|------|
| Оглавление | [docs/README.md](docs/README.md) |
| Краткое ТЗ | [docs/00_КРАТКИЕ_ТЕХНИЧЕСКИЕ_ТРЕБОВАНИЯ.md](docs/00_КРАТКИЕ_ТЕХНИЧЕСКИЕ_ТРЕБОВАНИЯ.md) |
| Сценарии приёмки | [docs/02_СЦЕНАРИИ_И_ПРИЁМКА.md](docs/02_СЦЕНАРИИ_И_ПРИЁМКА.md) |
| Telegram / API | [docs/09_API_И_TELEGRAM.md](docs/09_API_И_TELEGRAM.md) |
| Helpdesk / бот | [docs/12_АРХИТЕКТУРА_БОТ_HELPDESK.md](docs/12_АРХИТЕКТУРА_БОТ_HELPDESK.md) |

---

## Лицензия и статус

Учебный / MVP-прототип. Продакшен-контур (PostgreSQL, Celery, S3) описан в `docs/`, в этом репозитории **не реализован**.