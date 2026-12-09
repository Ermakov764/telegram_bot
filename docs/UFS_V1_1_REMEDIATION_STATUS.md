# UFS V1.1 — статус исправлений (живой отчёт)

Обновляется по мере коммитов. Формат: **FIXED** | **PARTIAL** | **OPEN** | **BLOCKED** (нет Docker/зависимости).

**Последний коммит:** см. `git log -1`  
**Docker на машине разработки:** на момент последней проверки daemon недоступен → интеграция R01/R46 и T04+ **BLOCKED** до `docker compose up`.

## P0 UFS

| ID | Статус | Коммит / заметки |
|----|--------|------------------|
| UFS-01 | PARTIAL | Потоковая сборка `assemble_parts_to_key`, streaming ClamAV `scan_stream`; нет нативного S3 MPU |
| UFS-02 | PARTIAL | `with_for_update`, `completed_version_id`, `sweep_expired_upload_sessions` |
| UFS-03 | PARTIAL | fail-closed: manager, customer link, payment; legacy чат/Telegram file_id отдельно |
| UFS-04 | PARTIAL | LibreOffice + curl в образе; USER `ufsapp`; приёмка R07 на образе — BLOCKED без Docker |
| UFS-05 | PARTIAL | `target_file_id`, UNIQUE version_no; Alembic каркас |
| UFS-06 | PARTIAL | worker UUID, recovery, heartbeat, unknown kind → failed; staging+fencing derivatives — OPEN |
| UFS-07 | PARTIAL | `require_scope_id` на маршрутах версий; gateway ACL по заявке |
| UFS-08 | FIXED | только `ufs_admin_ids`; безопасный DOM в admin |
| UFS-09 | PARTIAL | URL preview PDF/office_pdf; полный SCREEN_MAP viewer — OPEN |
| UFS-10 | PARTIAL | STRICT=1 → fail offline; R50 harness; многие T## всё ещё static-only |
| UFS-11 | PARTIAL | healthchecks, 127.0.0.1 bind, non-root user; prod compose отдельно — OPEN |

## P1 UFS (12–23)

| Диапазон | Статус |
|----------|--------|
| UFS-12–18 | OPEN (streaming download API, Excel pagination, PDF.js, архивы, media, OCR, diff) |
| UFS-19–20 | OPEN (backup — заглушка в maintenance job) |
| UFS-21 | PARTIAL (alembic/, миграция legacy script есть, полный cutover — OPEN) |
| UFS-22 | PARTIAL (admin metrics базовые; полный audit/retry UI — OPEN) |
| UFS-23 | OPEN (25 экранов SCREEN_MAP не встроены) |

## CRM P0/P1

| ID | Статус |
|----|--------|
| CRM-01 | FIXED (не закрывать ux29Sheet/ux29Edit при `renderChat`) |
| CRM-02–05 | OPEN / частично (preview generation; полный cursor/drafts/Abort — нет) |
| CRM-06–07 | OPEN |
| CRM-08 | OPEN |

## Тесты

| Набор | Команда | Без Docker | С Docker (ожидание) |
|-------|---------|------------|---------------------|
| T01–T100 | `ACCEPTANCE_STRICT=1 python3 scripts/run_acceptance_100.py` | 57/43 fail | должны проходить integration |
| R01–R50 | `ACCEPTANCE_STRICT=1 python3 scripts/run_remediation_r50.py` | static pass, integration BLOCKED | R01 SHA, R46 ready |
| Unit | `python3 scripts/test_ufs_unit.py` | OK | OK |

Артефакты: `Universal_File_Service_V1/tests/results.json`, `remediation_r50.json`.

## Условия выпуска (§10 документа)

Все пункты чек-листа — **не выполнены** до зелёной integration-матрицы на реальном Compose и закрытия OPEN/PARTIAL выше.