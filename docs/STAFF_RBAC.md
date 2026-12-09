# Staff roles (Wave C)

## Модель

- Таблица `crm_staff_roles` (telegram_id PK, role, active, note).
- Роли: `manager`, `executor`, `ufs_admin`, `administrator`, `superuser`.
- Админ Mini App: `/admin` (Telegram WebApp), API `/api/admin/*`, доступ по `ADMIN_TELEGRAM_IDS` или роли `administrator` в CRM staff.
- `CRM_STAFF_FROM_DB=1` — `config.manager_ids()` / `executor_ids()` / `ufs_admin_ids()` читают **только** активные строки БД (если не пусто).
- Без БД или пустой таблицы — fallback на `MANAGER_TELEGRAM_IDS`, `EXECUTOR_TELEGRAM_IDS`, `UFS_ADMIN_TELEGRAM_IDS`.
- **UFS admin больше не подставляется из списка менеджеров** — только `UFS_ADMIN_TELEGRAM_IDS` или БД.

## Миграция из .env

```bash
export CRM_DATABASE_URL=postgresql+psycopg://crm:crm@127.0.0.1:5434/crm
export CRM_STAFF_FROM_DB=1
.venv/bin/python scripts/crm_migrate_staff.py
```

## UI

Полноценная админка назначения/отзыва ролей — отдельный эпик (API `bot/staff_registry.upsert_staff_role` готов для скриптов и будущего UI).