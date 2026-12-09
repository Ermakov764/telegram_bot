# Интеграция Universal File Service (UFS) с telegram_bot

## Локальный стек

```bash
cd project/telegram_bot_test
export UFS_INTERNAL_AUTH_KEY=dev-internal-key
docker compose -f docker-compose.ufs.yml up -d --build
```

API: `http://127.0.0.1:8090/internal/v1` (только внутренняя сеть; браузер не ходит напрямую).

## CRM / Mini App

Переменные в `.env` бота:

| Переменная | Описание |
|---|---|
| `UFS_ENABLED` | `1` — зеркалировать загрузки менеджера в UFS |
| `UFS_BASE_URL` | URL сервиса, например `http://127.0.0.1:8090` |
| `UFS_INTERNAL_AUTH_KEY` | Токен `X-File-Service-Token` |

При `UFS_ENABLED=0` сохраняется прежний поток: Telegram storage + `bot/file_preview.py`.

При включении UFS после загрузки в Telegram в запись файла добавляется `ufs_version_id`; preview/download сначала обращаются к UFS, при ошибке — fallback на legacy.

## Тесты

```bash
python3 scripts/test_ufs_unit.py
UFS_INTERNAL_AUTH_KEY=dev-internal-key python3 scripts/test_ufs_smoke.py
```

Матрица приёмки: `Universal_File_Service_V1/tests/ACCEPTANCE.md` (T01–T100).

```bash
export UFS_INTERNAL_AUTH_KEY=dev-internal-key
docker compose -f docker-compose.ufs.yml up -d --build
# Полная матрица T01–T100 → Universal_File_Service_V1/tests/results.json
ACCEPTANCE_STRICT=1 python3 scripts/run_acceptance_100.py
python3 scripts/test_ufs_unit.py
```

Цель: `summary.failed` = 0 в `results.json`. Без Docker integration-слой помечается fail при `ACCEPTANCE_STRICT=1`.

Админка (менеджеры из `UFS_ADMIN_TELEGRAM_IDS` или `MANAGER_TELEGRAM_IDS`): `/api/manager/files-admin/page`.

Стек: API (`file-service`, worker выключен) + `file-service-worker` (только очередь).

## Админка

Технические endpoints: `/internal/v1/admin/*` (jobs, policies, audit, health). UI прототипа не копируется в production; используйте CRM gateway или отдельный internal UI за VPN.