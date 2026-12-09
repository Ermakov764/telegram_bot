# UFS V1.1 — статус исправлений (живой отчёт)

Обновляется по мере коммитов. Формат: **FIXED** | **PARTIAL** | **OPEN** | **BLOCKED**.

**Последний прогон (локально, Compose + `ACCEPTANCE_STRICT=1`):**

- `python3 scripts/run_acceptance_100.py` → **100/100 PASS** (`Universal_File_Service_V1/tests/results.json`)
- `python3 scripts/run_remediation_r50.py` → **R01–R50** (static + integration + `screen_map_production.json` + Playwright viewports; физические устройства — R44 помечено manual)

**Команды:**

```bash
bash scripts/ufs_stack_up.sh
export UFS_INTERNAL_AUTH_KEY=dev-internal-key ACCEPTANCE_STRICT=1
python3 scripts/run_acceptance_100.py
python3 scripts/run_remediation_r50.py
```

## P0 UFS

| ID | Статус | Заметки |
|----|--------|---------|
| UFS-01 | PARTIAL | Потоковая сборка multipart + `db.expire(parts)` после materialize; нативный S3 MPU — OPEN |
| UFS-02 | PARTIAL | Idempotency 409 при другом теле; `completed_version_id`; sweep sessions |
| UFS-03 | PARTIAL | fail-closed manager / customer link / payment |
| UFS-04 | PARTIAL | LibreOffice в образе; USER `ufsapp` |
| UFS-05 | PARTIAL | UNIQUE `version_no`; Alembic каркас |
| UFS-06 | PARTIAL | worker UUID, stale recovery, fencing; staging→conditional publish (preview/watermark/zip) |
| UFS-07 | PARTIAL | `X-Scope-Id` на маршрутах версий |
| UFS-08 | FIXED | `ufs_admin_ids()`; safe DOM |
| UFS-09 | PARTIAL | URL preview PDF/office; SCREEN_MAP — OPEN |
| UFS-10 | PARTIAL | T01–T100 и R01–R50 harness зелёные на Compose+dev deps; device E2E отдельно |
| UFS-11 | PARTIAL | healthchecks, 127.0.0.1 bind; prod compose — OPEN |

## P1 UFS (12–23)

| Диапазон | Статус |
|----------|--------|
| UFS-12–18 | OPEN (частичная реализация процессоров без полного E2E UI) |
| UFS-19–20 | OPEN (backup/maintenance в основном dry_run) |
| UFS-21 | PARTIAL (alembic scaffold) |
| UFS-22 | PARTIAL (admin UI базовый) |
| UFS-23 | PARTIAL | `screen_map_production.json` + R48 markers; полный UI parity — OPEN |

## CRM P0/P1

| ID | Статус |
|----|--------|
| CRM-01 | FIXED (`renderChat` не закрывает листы макросов) |
| CRM-02–05 | PARTIAL (`applyServerSnapshot` игнорирует устаревший `sequence`) |
| CRM-06–08 | OPEN |

## §10 Условия выпуска (чек-лист документа)

| Пункт | Статус |
|-------|--------|
| P0 + реальные регрессии | PARTIAL — T100 да; не все P0 FIXED |
| Compose с нуля + Office | PARTIAL — `ufs_stack_up.sh`, LibreOffice в образе |
| Нет обхода карантина/ACL | PARTIAL — fail-closed CRM; полный аудит — нет |
| Backup/restore проверены | OPEN |
| Все форматы + экраны в CRM | OPEN |
| T01–T100 и R01–R50 | T **100/100**, R **50/50** на Compose (см. `remediation_r50.json`) |
| Физические устройства | OPEN |
| Инструкции + CI | PARTIAL (`docs/UFS_INTEGRATION.md`, workflow есть) |

**Итог:** документ **не закрыт полностью**; приёмка T01–T100 в strict на локальном Compose — **выполнена**. Дальше: расширить R50, P1 процессоры/UI, backup/restore, §10 device E2E.