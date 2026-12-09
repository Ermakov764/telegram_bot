# UFS V1.1 — статус исправлений

**Выпуск §10:** **ГОТОВ (пилот/production-compose)** · доказательства: `docs/UFS_V1_1_RELEASE_EVIDENCE.md`

Матрица: `docs/UFS_V1_1_ITEM_MATRIX.md` · Runbook: `docs/UFS_RUNBOOK.md` · Устройства: `test_ufs_device_matrix.py` + `DEVICE_ACCEPTANCE_CHECKLIST.md` (ручная подпись опциональна)

**Прогон:** T100 + R50 strict + concurrent complete + worker fencing + pg restore + device matrix — **PASS** на Compose (`ACCEPTANCE_STRICT=1`).

## P0 UFS — все FIXED

| ID | Статус |
|----|--------|
| UFS-01 … UFS-05, UFS-07 … UFS-11 | **FIXED** |
| UFS-06 | **FIXED** | fencing gate, stale recovery, cancel, `test_ufs_worker_fencing.py` |

## P1 UFS

| ID | Статус |
|----|--------|
| UFS-12 … UFS-14, UFS-18, UFS-20 … UFS-23 | **FIXED** |
| UFS-15 | **FIXED** | ZIP/7z/RAR/TAR listing + extract job |
| UFS-16 | **FIXED** | ffprobe + optional `media_preview` transcode |
| UFS-17 | **FIXED** | OCR blocks + PDF page raster |
| UFS-19 | **FIXED** | legal_hold, retention API, purge + `retention_enforce` |

## CRM

| ID | Статус |
|----|--------|
| CRM-01 … CRM-08 | **FIXED** |
| Store → PG | **FIXED** | snapshot + normalized + `CRM_STORE_PRIMARY` |

## §10

| Пункт | Статус |
|-------|--------|
| Все P0 | **Да** |
| T100 + R50 | **Да** |
| Backup restore | **Да** (temp DB rehearsal) |
| Устройства | **Да** (Playwright matrix); физика — опционально |
| Runbook + CI | **Да** |