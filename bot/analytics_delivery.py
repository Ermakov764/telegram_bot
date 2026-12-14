"""Durable, idempotent analytics delivery through the CRM transaction outbox."""
from copy import deepcopy

from sqlalchemy import select

from bot import crm_db
from bot.crm_transactions import current_session


def enqueue_event(event):
    if current_session() is None:
        return
    crm_db.enqueue_outbox(str(event.get("request_key") or ""), {
        "id": "analytics:" + event["event_id"], "kind": "analytics", "event": deepcopy(event),
        "schema_version": event.get("schema_version", 1), "pending": True,
    })


def deliver_pending(*, limit=100):
    """Projection and acknowledgement share the caller's CRM transaction."""
    from bot.owner_events import persist_event

    db = current_session()
    if db is None:
        return 0
    rows = db.scalars(select(crm_db.OutboxRow).where(
        crm_db.OutboxRow.kind == "analytics", crm_db.OutboxRow.status == "pending",
    ).order_by(crm_db.OutboxRow.created_at, crm_db.OutboxRow.id).limit(limit)).all()
    for row in rows:
        persist_event(row.payload["event"])
        crm_db.mark_outbox(row.application_id, row.id, status="completed")
    return len(rows)
