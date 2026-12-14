"""PostgreSQL mirror for commercial `store.json` (§10 CRM commercial layer)."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from bot import crm_db
from bot.config import settings

log = logging.getLogger(__name__)

SNAPSHOT_ID = "commercial_v1"


def store_mirror_enabled() -> bool:
    return bool(settings.crm_use_pg_store) and crm_db.crm_pg_enabled()


def sync_payload(payload: dict) -> None:
    if not store_mirror_enabled() or crm_db.StoreSnapshotRow is None:
        return
    crm_db.init_crm_db()
    now = datetime.now(timezone.utc)
    with crm_db.session() as db:
        row = db.get(crm_db.StoreSnapshotRow, SNAPSHOT_ID)
        if row is None:
            row = crm_db.StoreSnapshotRow(id=SNAPSHOT_ID, payload=payload, store_rev=None, updated_at=now)
            db.add(row)
        else:
            row.payload = payload
            row.updated_at = now
        db.commit()


def load_payload() -> dict | None:
    if not store_mirror_enabled() or crm_db.StoreSnapshotRow is None:
        return None
    crm_db.init_crm_db()
    with crm_db.session() as db:
        row = db.get(crm_db.StoreSnapshotRow, SNAPSHOT_ID)
        if not row or not row.payload:
            return None
        return dict(row.payload)


def apply_payload_to_store(st: object, raw: dict, *, source: str = "postgresql") -> bool:
    from bot.storage import MemoryStore

    if not isinstance(st, MemoryStore):
        return False
    try:
        st.applications = {}
        st.orders = {}
        st.work_tasks = {}
        st._load_core(raw)
        st._load_admin(raw)
        st._load_executor_owner(raw)
        st._load_audit(raw)
        log.info("CRM store loaded from %s", source)
        return True
    except Exception:
        log.exception("CRM store hydrate failed (%s)", source)
        return False


def hydrate_memory_store(st: object) -> bool:
    if not settings.crm_store_primary:
        return False
    if settings.crm_normalized_store:
        from bot.crm_entities import load_payload as load_normalized

        raw = load_normalized()
        if raw and apply_payload_to_store(st, raw, source="postgresql-normalized"):
            return True
    raw = load_payload()
    if not raw:
        return False
    return apply_payload_to_store(st, raw, source="postgresql-snapshot")
