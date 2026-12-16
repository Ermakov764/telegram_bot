"""Outbox helpers: JSON store + optional PostgreSQL mirror (CRM-05/08)."""
from __future__ import annotations

from uuid import uuid4

from bot import crm_db
from services.crm.infrastructure.messaging.outbox import CURRENT_EVENT_VERSION, OutboxEvent


def append_manager_outbox(app, event: dict | None = None, **fields) -> OutboxEvent:
    row = dict(event or {})
    row.setdefault("id", uuid4().hex)
    row.setdefault("pending", True)
    row.setdefault("schema_version", CURRENT_EVENT_VERSION)
    row.update(fields)
    app.manager_panel.setdefault("outbox", []).append(row)
    crm_db.enqueue_outbox(app.id, row)
    return row


def outbox_delivery_finished(app, event: dict) -> None:
    event["pending"] = False
    event_id = str(event.get("id") or "")
    if event_id:
        crm_db.mark_outbox(app.id, event_id, status="completed")


def outbox_delivery_failed(app, event: dict, error: str) -> None:
    event_id = str(event.get("id") or "")
    if event_id:
        crm_db.mark_outbox(app.id, event_id, status="pending", error=error)


def outbox_delivery_cancelled(app, event: dict, reason: str) -> None:
    event["pending"] = False
    event["cancelled_reason"] = str(reason or "cancelled")[:64]
    event_id = str(event.get("id") or "")
    if event_id:
        crm_db.mark_outbox(app.id, event_id, status="cancelled", error=event["cancelled_reason"])


def hydrate_outbox_from_pg(store) -> None:
    if not crm_db.crm_pg_enabled():
        return
    crm_db.init_crm_db()
    for app in store.applications.values():
        crm_db.reconcile_outbox_from_pg(app)
