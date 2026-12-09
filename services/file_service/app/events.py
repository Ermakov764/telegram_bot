from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import FileOutbox


def emit(
    db: Session,
    *,
    event_type: str,
    scope_id: str,
    aggregate_id: str,
    data: dict,
    correlation_id: str | None = None,
) -> FileOutbox:
    seq = db.scalar(select(func.max(FileOutbox.sequence)).where(FileOutbox.scope_id == scope_id)) or 0
    row = FileOutbox(
        scope_id=scope_id,
        aggregate_id=aggregate_id,
        sequence=int(seq) + 1,
        event_type=event_type,
        payload_json={
            "event_id": str(uuid.uuid4()),
            "scope_id": scope_id,
            "aggregate_id": aggregate_id,
            "sequence": int(seq) + 1,
            "schema_version": 1,
            "type": event_type,
            "occurred_at": datetime.now(timezone.utc).isoformat(),
            "correlation_id": correlation_id,
            "data": data,
        },
        correlation_id=correlation_id,
    )
    db.add(row)
    db.flush()
    return row


def list_events(db: Session, scope_id: str, *, cursor: int = 0, limit: int = 50) -> dict:
    limit = min(limit, 100)
    rows = db.scalars(
        select(FileOutbox)
        .where(FileOutbox.scope_id == scope_id, FileOutbox.sequence > cursor)
        .order_by(FileOutbox.sequence.asc())
        .limit(limit + 1)
    ).all()
    items = [row.payload_json for row in rows[:limit]]
    next_cursor = rows[limit - 1].sequence if len(rows) > limit and rows else (rows[-1].sequence if rows else cursor)
    return {"items": items, "next_cursor": next_cursor if len(rows) > limit else None}