"""Shared timestamp and audit helpers for the file domain."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models import FileAudit


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def audit(db: Session, *, actor: str, action: str, scope_id: str, entity_id: str, outcome: str, details: dict | None = None) -> None:
    db.add(
        FileAudit(
            actor=actor,
            action=action,
            scope_id=scope_id,
            entity_id=entity_id,
            outcome=outcome,
            details_json=details,
        )
    )
