# UFS V1.1 — доказательства выпуска (§10)

Обновляйте после каждого release CI.

| §10 пункт | Доказательство |
|-----------|----------------|
| P0 UFS | `docs/UFS_V1_1_ITEM_MATRIX.md` — все P0 **FIXED**; `test_ufs_worker_fencing.py` |
| Compose + Office + restart | CI `docker compose up`; R07–R08; `test_ufs_compose_restart.py` |
| Карантин / ACL / финансы | R04–R05, R13, R30, R40, R45; `run_crm_r40.py` |
| Backup + restore | `ufs_pg_restore_rehearsal.py`, maintenance `backup_restore_rehearsal` |
| Форматы + CRM UI | T integration + SCREEN_MAP R48; PDF.js vendor |
| T01–T100, R01–R50 | `run_acceptance_100.py`, `run_remediation_r50.py` strict |
| Устройства | `test_ufs_device_matrix.py` (13 viewports); ручная таблица — опциональная подпись |
| Runbook / CI | `UFS_RUNBOOK.md`, `.github/workflows/ufs-acceptance.yml` |

## CRM production store

```env
CRM_DATABASE_URL=postgresql+psycopg://crm:crm@127.0.0.1:5434/crm
CRM_USE_PG_STORE=1
CRM_NORMALIZED_STORE=1
CRM_STORE_PRIMARY=1
```

Миграция: `crm_migrate_store_to_pg.py`, `crm_migrate_normalized.py`.

## Остаточные ограничения (не блокируют пилот)

- Физические iOS/Android: surrogate = Playwright; при необходимости заполнить `DEVICE_ACCEPTANCE_CHECKLIST.md`.
- Нативный S3 multipart upload (MPU) не реализован — потоковая сборка частей в quarantine.
- CRM `body` JSONB: нормализованы id/status/indexes, не star-schema.