# UFS + Manager — runbook (пилот / CI)

## Локальный стек

```bash
cd project/telegram_bot_test
export UFS_INTERNAL_AUTH_KEY=dev-internal-key
bash scripts/ufs_stack_up.sh
```

## Приёмка (обязательно перед релизом)

```bash
export UFS_BASE_URL=http://127.0.0.1:8090 UFS_INTERNAL_AUTH_KEY=dev-internal-key ACCEPTANCE_STRICT=1
python3 scripts/run_acceptance_100.py          # T01–T100 → results.json
python3 scripts/run_remediation_r50.py         # R01–R50 → remediation_r50.json
python3 scripts/run_screen_map_parity.py       # 25 экранов + UI hooks
```

Ненулевой exit при FAILED в strict.

## Production overlay

```bash
export UFS_INTERNAL_AUTH_KEY=... UFS_POSTGRES_PASSWORD=... UFS_DATABASE_URL=postgresql+psycopg://...
docker compose -f docker-compose.ufs.yml -f docker-compose.ufs.prod.yml config
docker compose -f docker-compose.ufs.yml -f docker-compose.ufs.prod.yml up -d --build
```

Наружу не публикуются порты UFS/Postgres/MinIO/ClamAV (только bot gateway).

## Миграции UFS DB

```bash
cd services/file_service
alembic upgrade head
```

## Backup (пилот)

Через admin API: `POST /internal/v1/admin/maintenance` `{"kind":"backup_metadata","dry_run":false}` — снимок counts + JSON в S3 derivatives bucket. Полное восстановление БД+объектов — отдельная процедура (§10 UFS-20).

## Rollback UFS

- `UFS_ENABLED=0` в bot — legacy Telegram read path (см. T99).
- Новые загрузки при включённом UFS не должны обходить карантин.

## Ручные проверки (§10)

- Физические iOS/Android: материалы, PDF, Excel paging, чат+макросы (CRM-01), safe area (CRM-06).
- См. `docs/SCREEN_MAP_PARITY.md` и чек-лист R42–R44 в remediation doc.