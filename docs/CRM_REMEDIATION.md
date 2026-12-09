# CRM remediation closure (UFS §5)

## Backend

- **CRM-08:** `bot/manager_finance_service.py` — `verify_manager_payment`, `reject_manager_payment`, `dispatch_delivery_manifest`; legacy REST + Telegram callbacks + panel commands.
- **CRM-04/05:** idempotency lease, `GET /api/manager/requests/{id}/commands/{key}`, optional `CRM_DATABASE_URL` outbox/journal (`bot/crm_db.py`, `bot/crm_outbox.py`).
- **CRM-02/07:** `row_lite`, `GET …/conversation`, hydrate detail on demand.

## Frontend (`webapp/manager_v2`)

- **CRM-01:** incremental `appendChatMessages` when overlays/focus active (`integration.js`).
- **CRM-02:** cursor sync, `chatNewJump`, lite bootstrap does not wipe `logs`.
- **CRM-03:** `nav-stack.js` — stack, backdrop, Escape, dirty quote confirm.
- **CRM-04:** quote save queue + `pagehide` keepalive.
- **CRM-05:** `httpGeneration`, command status on 502.
- **CRM-06:** safe area sum + keyboard compose padding.
- **CRM-07:** blob revoke in `viewer.js`, preview budget in `integration.js`.

## Verification

```bash
.venv/bin/python scripts/test_crm_audit_fixes.py
.venv/bin/python scripts/run_crm_r40.py
```

## Still outside CRM “full commercial”

- **Store PG (partial):** `bot/crm_store.py` mirrors full `store.json` to `crm_store_snapshot` when `CRM_DATABASE_URL` + `CRM_USE_PG_STORE=1`; `scripts/crm_migrate_store_to_pg.py`; optional `CRM_STORE_PRIMARY=1`.
- **Normalized store:** `bot/crm_entities.py` (`crm_applications`, `crm_orders`, `crm_work_tasks`, `crm_store_aux`); `CRM_NORMALIZED_STORE=1`; `scripts/crm_migrate_normalized.py`.
- Device matrix / manual Telegram clients (§10).

Optional PG:

```bash
docker compose -f docker-compose.crm.yml up -d
# CRM_DATABASE_URL=postgresql+psycopg://crm:crm@127.0.0.1:5433/crm
```