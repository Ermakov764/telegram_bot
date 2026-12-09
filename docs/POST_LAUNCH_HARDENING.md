# Post-launch hardening (волны A / B / C)

## Volна A (P0) — сделано в коде

- `run_preview_job`: ошибки конвертации → `preview_status=error`, job `failed`.
- Upload parts: проверка `X-Scope-Id` == session.scope, streaming body с лимитом размера части.
- `complete_upload`: `s3.read_prefix` вместо полного `join` для sniff.
- Office: при `UFS_OFFICE_NET_ISOLATE=1` без firejail/unshare → `isolation_unavailable`.

## Volна B (P1)

- Backup: `backup_database` + `pg_dump_failed` → job `failed`; опционально `UFS_BACKUP_OFFSITE_BUCKET`.
- Search: исключён `lifecycle=trash`; `UFS_READY_REQUIRES_CLAMAV=1` для strict readiness.
- `nav-stack.js`: dirty на все причины, один backdrop listener, route layers под диалогами.
- `UFS_FORBID_INSECURE_DEFAULTS=1` — запрет dev internal key (UFS + bot config).
- `ufs_admin_ids` без fallback на менеджеров.

## Volна C

- Search `mode=semantic` → ответ `mode=token_overlap` + пояснение (не embeddings).
- Staff RBAC: `crm_staff_roles`, `staff_registry.py`, `crm_migrate_staff.py` — см. `STAFF_RBAC.md`.

## Остаётся на прод

- Preview: потоковая выдача в конвертеры (temp files) вместо `get_bytes` целиком.
- Off-site backup на отдельный аккаунт/регион.
- UI админки сотрудников и мгновенный отзыв без деплоя.