"""Append-only business audit and status history.

The JSON prototype cannot enforce immutability at the database level, so the
writer never mutates or deletes existing rows.  Every row contains a hash of the
previous row, which makes accidental edits detectable.
"""

from __future__ import annotations

import copy
import hashlib
import json
from typing import Any
from uuid import uuid4

from bot.domain_models import utc_now_iso
from bot.event_contracts import EVENT_SCHEMA_VERSION, AuditEvent, StatusEvent, TaskEvent


def _row_hash(row: dict[str, Any], previous_hash: str) -> str:
    payload = {**row, "previous_hash": previous_hash}
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


def record_audit(
    store: Any,
    *,
    action: str,
    entity_type: str,
    entity_id: str,
    actor_id: int | str | None = None,
    actor_role: str = "",
    old_value: Any = None,
    new_value: Any = None,
    reason: str = "",
    source: str = "backend",
    request_id: str = "",
    entity_label: str = "",
    ip_address: str = "",
) -> AuditEvent:
    log = getattr(store, "audit_log", None)
    if log is None:
        log = []
        setattr(store, "audit_log", log)
    previous_hash = str(log[-1].get("hash") or "") if log else ""
    row = {
        "id": uuid4().hex,
        "schema_version": EVENT_SCHEMA_VERSION,
        "actor_id": "" if actor_id is None else str(actor_id),
        "actor_role": actor_role,
        "action": action,
        "entity_type": entity_type,
        "entity_id": str(entity_id),
        "entity_label": entity_label,
        "old_value": copy.deepcopy(old_value),
        "new_value": copy.deepcopy(new_value),
        "reason": str(reason or "")[:2000],
        "source": source,
        "request_id": str(request_id or "")[:200],
        "ip_address": str(ip_address or "")[:100],
        "created_at": utc_now_iso(),
    }
    row["previous_hash"] = previous_hash
    row["hash"] = _row_hash(row, previous_hash)
    log.append(row)
    return row


def record_status_change(
    store: Any,
    *,
    entity_type: str,
    entity_id: str,
    old_status: str,
    new_status: str,
    actor_id: int | str | None = None,
    actor_role: str = "",
    reason: str = "",
    source: str = "backend",
    request_id: str = "",
) -> StatusEvent:
    history = getattr(store, "status_history", None)
    if history is None:
        history = []
        setattr(store, "status_history", history)
    row = {
        "id": uuid4().hex,
        "schema_version": EVENT_SCHEMA_VERSION,
        "entity_type": entity_type,
        "entity_id": str(entity_id),
        "old_status": old_status,
        "new_status": new_status,
        "actor_id": "" if actor_id is None else str(actor_id),
        "actor_role": actor_role,
        "reason": str(reason or "")[:2000],
        "source": source,
        "request_id": str(request_id or "")[:200],
        "created_at": utc_now_iso(),
    }
    history.append(row)
    record_audit(
        store,
        action=f"{entity_type}.status_changed",
        entity_type=entity_type,
        entity_id=entity_id,
        actor_id=actor_id,
        actor_role=actor_role,
        old_value={"status": old_status},
        new_value={"status": new_status},
        reason=reason,
        source=source,
        request_id=request_id,
    )
    return row


def record_task_event(
    store: Any,
    *,
    task_id: str,
    event: str,
    actor_id: int | str | None = None,
    payload: dict[str, Any] | None = None,
) -> TaskEvent:
    events = getattr(store, "task_events", None)
    if events is None:
        events = []
        setattr(store, "task_events", events)
    row = {
        "id": uuid4().hex,
        "schema_version": EVENT_SCHEMA_VERSION,
        "task_id": str(task_id),
        "event": event,
        "actor_id": "" if actor_id is None else str(actor_id),
        "payload": payload or {},
        "created_at": utc_now_iso(),
    }
    events.append(row)
    return row


def record_login_view(
    store: Any,
    *,
    actor_id: int | str,
    actor_role: str,
    target_user_id: int | str,
    reason: str = "",
    source: str = "telegram",
) -> dict[str, Any]:
    rows = getattr(store, "login_view_log", None)
    if rows is None:
        rows = []
        setattr(store, "login_view_log", rows)
    row = {
        "id": uuid4().hex,
        "schema_version": EVENT_SCHEMA_VERSION,
        "actor_id": str(actor_id),
        "actor_role": actor_role,
        "target_user_id": str(target_user_id),
        "reason": str(reason or "")[:500],
        "source": source,
        "created_at": utc_now_iso(),
    }
    rows.append(row)
    record_audit(
        store,
        action="user.login_viewed",
        entity_type="user",
        entity_id=str(target_user_id),
        actor_id=actor_id,
        actor_role=actor_role,
        reason=reason,
        source=source,
    )
    return row


def record_file_access(
    store: Any,
    *,
    actor_id: int | str,
    actor_role: str,
    file_id: str,
    application_id: str = "",
    order_id: str = "",
    action: str = "download",
    source: str = "webapp",
) -> dict[str, Any]:
    rows = getattr(store, "file_access_logs", None)
    if rows is None:
        rows = []
        setattr(store, "file_access_logs", rows)
    row = {
        "id": uuid4().hex,
        "schema_version": EVENT_SCHEMA_VERSION,
        "actor_id": str(actor_id),
        "actor_role": actor_role,
        "file_id": str(file_id),
        "application_id": str(application_id),
        "order_id": str(order_id),
        "action": action,
        "source": source,
        "created_at": utc_now_iso(),
    }
    rows.append(row)
    return row


def audit_rows(
    store: Any,
    *,
    entity_type: str = "",
    entity_id: str = "",
    action: str = "",
    limit: int = 200,
) -> list[dict[str, Any]]:
    rows = list(getattr(store, "audit_log", []) or [])
    if entity_type:
        rows = [row for row in rows if row.get("entity_type") == entity_type]
    if entity_id:
        rows = [row for row in rows if str(row.get("entity_id")) == str(entity_id)]
    if action:
        rows = [row for row in rows if row.get("action") == action or str(row.get("action", "")).startswith(action)]
    return list(reversed(rows[-max(1, min(limit, 1000)) :]))


def verify_audit_chain(store: Any) -> tuple[bool, str]:
    previous = ""
    rows = list(getattr(store, "audit_log", []) or [])
    for index, row in enumerate(rows):
        stored = str(row.get("hash") or "")
        expected = _row_hash({k: v for k, v in row.items() if k != "hash"}, previous)
        if stored != expected:
            return False, f"Нарушена целостность аудита в записи {index + 1}"
        previous = stored
    return True, "Цепочка аудита целостна"

