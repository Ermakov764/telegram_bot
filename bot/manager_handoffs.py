"""Shift handoff preview, acceptance and atomic object transfer.

A handoff is a two-step operation: the sender freezes a preview of the objects
and open tasks, the recipient accepts it.  The previous owner keeps access until
acceptance.  Acceptance re-checks ownership and moves all selected objects in one
transaction so two managers can never own the same object.
"""

from __future__ import annotations

from uuid import uuid4

from bot import admin_panel_list, manager_panel as panel
from bot.config import settings
from bot.storage import MemoryStore, utc_now_iso

OPEN_TASK_STATES = {"queued", "claimed"}
URGENT_STATES = {"verify", "review", "payout", "refund"}


class HandoffError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _store_handoffs(st: MemoryStore) -> list[dict]:
    if not hasattr(st, "manager_handoffs"):
        st.manager_handoffs = []
    return st.manager_handoffs


def _find(st: MemoryStore, handoff_id: str) -> dict:
    for row in _store_handoffs(st):
        if row.get("id") == handoff_id:
            return row
    raise HandoffError("NOT_FOUND", "Передача не найдена")


def _manager_ids() -> set[int]:
    return settings.manager_ids()


def _require_manager(manager_id: int, *, label: str) -> None:
    if manager_id not in _manager_ids():
        raise HandoffError("MANAGER_UNAVAILABLE", f"{label} недоступен")


def _owner(st: MemoryStore, app_id: str) -> int | None:
    app = st.applications.get(app_id)
    return panel.owner(st, app) if app else None


def _open_tasks(st: MemoryStore, app_id: str, order_id: str | None) -> int:
    return sum(
        1
        for task in st.work_tasks.values()
        if task.entity_id in {app_id, order_id}
        and task.status in OPEN_TASK_STATES
    )


def _reconcile_ids(st: MemoryStore) -> set[str]:
    return admin_panel_list._reconcile_ids(st)


def object_preview(st: MemoryStore, app_id: str, from_id: int) -> dict:
    app = st.applications.get(app_id)
    if not app:
        raise HandoffError("NOT_FOUND", f"Объект {app_id} не найден")
    if panel.owner(st, app) != from_id:
        raise HandoffError("CONFLICT", f"Объект {app_id} уже передан другому менеджеру")
    order = st.order_for_application(app.id)
    status = panel.row_status(st, app, order)
    return {
        "id": app.id,
        "orderId": order.id if order else None,
        "displayId": app.manager_panel.get("number") or app.id[:8],
        "title": app.topic or app.work_type_name or "Заявка",
        "kind": "order" if order else "app",
        "status": status,
        "statusLabel": admin_panel_list.STATUS_LABELS.get(status, status),
        "version": panel.revision(st, app),
        "openTasks": _open_tasks(st, app.id, order.id if order else None),
        "unread": int(getattr(app, "customer_unread_manager", 0) or 0),
        "reconcile": app.id in _reconcile_ids(st),
        "urgent": status in URGENT_STATES,
    }


def preview(st: MemoryStore, *, from_id: int, object_ids: list[str]) -> dict:
    _require_manager(from_id, label="Менеджер")
    ids = list(dict.fromkeys(str(value) for value in object_ids if str(value)))
    if not ids:
        raise HandoffError("EMPTY", "Выберите хотя бы один объект")
    if len(ids) > 100:
        raise HandoffError("TOO_MANY", "За одну передачу можно выбрать не более 100 объектов")
    items = [object_preview(st, app_id, from_id) for app_id in ids]
    return {
        "fromManagerId": str(from_id),
        "items": items,
        "counts": {
            "objects": len(items),
            "openTasks": sum(item["openTasks"] for item in items),
            "urgent": sum(1 for item in items if item["urgent"]),
            "reconcile": sum(1 for item in items if item["reconcile"]),
            "unread": sum(item["unread"] for item in items),
        },
    }


def create(
    st: MemoryStore,
    *,
    actor_id: int,
    from_id: int,
    to_id: int,
    object_ids: list[str],
    reason: str,
    admin: bool = False,
) -> dict:
    reason = (reason or "").strip()
    if not reason:
        raise HandoffError("REASON_REQUIRED", "Укажите причину передачи")
    if len(reason) > 1000:
        raise HandoffError("REASON_TOO_LONG", "Причина передачи слишком длинная")
    if from_id == to_id:
        raise HandoffError("SAME_MANAGER", "Выберите другого получателя")
    _require_manager(from_id, label="Отправитель")
    _require_manager(to_id, label="Получатель")
    data = preview(st, from_id=from_id, object_ids=object_ids)
    now = utc_now_iso()
    row = {
        "id": str(uuid4()),
        "state": "pending",
        "from_manager_id": str(from_id),
        "to_manager_id": str(to_id),
        "created_by": str(actor_id),
        "admin_initiated": bool(admin),
        "reason": reason,
        "version": 1,
        "created_at": now,
        "updated_at": now,
        "accepted_at": None,
        "items": data["items"],
        "counts": data["counts"],
    }
    _store_handoffs(st).append(row)
    st.save()
    return public_view(row)


def accept(
    st: MemoryStore,
    *,
    handoff_id: str,
    actor_id: int,
    expected_version: int | None = None,
) -> dict:
    row = _find(st, handoff_id)
    target = int(row["to_manager_id"])
    if target != actor_id:
        raise HandoffError("FORBIDDEN", "Передачу принимает только получатель")
    if row["state"] == "accepted":
        return public_view(row)
    if row["state"] != "pending":
        raise HandoffError("BAD_STATE", "Передача уже отменена или недоступна")
    if expected_version is not None and int(row.get("version") or 1) != expected_version:
        raise HandoffError("STALE_VERSION", "Список задач изменился. Обновите передачу")
    _require_manager(target, label="Получатель")
    from_id = int(row["from_manager_id"])
    # Re-check the whole preview before changing anything. A single conflict
    # aborts the operation and forces the recipient to request a fresh preview.
    for item in row.get("items") or []:
        current = _owner(st, item["id"])
        if current != from_id:
            raise HandoffError("CONFLICT", f"Объект {item['id']} уже изменил ответственного")
        app = st.applications.get(item["id"])
        if not app or (item.get("version") and panel.revision(st, app) != item["version"]):
            raise HandoffError(
                "CONFLICT",
                f"Объект {item['id']} изменился после проверки. Обновите передачу",
            )
    now = utc_now_iso()
    for item in row.get("items") or []:
        app = st.applications.get(item["id"])
        if not app:
            raise HandoffError("CONFLICT", f"Объект {item['id']} больше недоступен")
        order = st.order_for_application(app.id)
        for task in st.work_tasks.values():
            if task.entity_id in {app.id, order.id if order else None} and task.status in OPEN_TASK_STATES:
                task.claimed_by = target
                task.status = "claimed"
                task.updated_at = now
        app.manager_panel.setdefault("transfers", []).append(
            {
                "from": from_id,
                "to": target,
                "reason": row["reason"],
                "time": now,
                "by_admin": int(row["created_by"]) if row.get("admin_initiated") else None,
                "source": "handoff",
                "handoff_id": row["id"],
            }
        )
        app.manager_panel["owner_id"] = target
        if order:
            order.manager_telegram_id = target
        app.manager_panel.pop("quote_draft", None)
        panel.audit(
            app,
            actor_id,
            f"Handoff {row['id'][:8]}: {from_id} → {target}. {row['reason']}",
        )
        item["accepted"] = True
        item["acceptedAt"] = now
    _transfer_reconcile_preferences(st, row, from_id, target)
    from bot.notification_access import cancel_pending_for_application

    for item in row.get("items") or []:
        order = st.order_for_application(item["id"])
        cancel_pending_for_application(
            application_id=item["id"],
            order_id=order.id if order else None,
            keep_recipient=target,
            role="manager",
            reason="assignment_changed",
        )
    row["state"] = "accepted"
    row["accepted_at"] = now
    row["accepted_by"] = str(actor_id)
    row["updated_at"] = now
    row["version"] = int(row.get("version") or 1) + 1
    st.save()
    return public_view(row)


def cancel(st: MemoryStore, *, handoff_id: str, actor_id: int, reason: str = "", admin: bool = False) -> dict:
    row = _find(st, handoff_id)
    if row["state"] == "cancelled":
        return public_view(row)
    if row["state"] != "pending":
        raise HandoffError("BAD_STATE", "Принятую передачу нельзя отменить")
    if not admin and int(row["from_manager_id"]) != actor_id:
        raise HandoffError("FORBIDDEN", "Отменить передачу может отправитель или администратор")
    row["state"] = "cancelled"
    row["cancel_reason"] = (reason or "").strip()[:1000]
    row["updated_at"] = utc_now_iso()
    row["version"] = int(row.get("version") or 1) + 1
    st.save()
    return public_view(row)


def public_view(row: dict) -> dict:
    return dict(row)


def get_handoff(st: MemoryStore, handoff_id: str) -> dict:
    return public_view(_find(st, handoff_id))


def list_handoffs(st: MemoryStore, *, manager_id: int | None = None) -> list[dict]:
    rows = list(_store_handoffs(st))
    if manager_id is not None:
        key = str(manager_id)
        rows = [
            row
            for row in rows
            if row.get("from_manager_id") == key or row.get("to_manager_id") == key
        ]
    rows.sort(key=lambda item: item.get("updated_at") or "", reverse=True)
    return [public_view(row) for row in rows]


def pending_for(st: MemoryStore, manager_id: int) -> list[dict]:
    key = str(manager_id)
    return [
        row
        for row in list_handoffs(st, manager_id=manager_id)
        if row.get("state") == "pending" and row.get("to_manager_id") == key
    ]


def pending_admin(st: MemoryStore) -> list[dict]:
    return [row for row in list_handoffs(st) if row.get("state") == "pending"]


def _transfer_reconcile_preferences(st, row, from_id, target):
    recon = _reconcile_ids(st)
    moved = [item["id"] for item in row.get("items") or [] if item["id"] in recon]
    if moved:
        from_ws = st.manager_workspace.setdefault(str(from_id), {})
        to_ws = st.manager_workspace.setdefault(str(target), {})
        from_prefs = from_ws.setdefault("preferences", {})
        to_prefs = to_ws.setdefault("preferences", {})
        old = set(from_prefs.get("reconcile") or [])
        old.difference_update(moved)
        from_prefs["reconcile"] = sorted(old)
        to_prefs["reconcile"] = sorted(set(to_prefs.get("reconcile") or []) | set(moved))
