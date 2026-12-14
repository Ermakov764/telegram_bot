"""Administrative workflows separated from HTTP routing."""

from __future__ import annotations
from datetime import datetime, timedelta, timezone
from bot import admin_panel_list, manager_panel as panel, storage
from bot import manager_handoffs
from bot.config import settings
from bot.manager_workspace_api import workspace
from bot.staff_access import StaffAccessError, create_invitation

from bot.domain_errors import DomainError, ErrorCode
from bot.admin_panel_support import (
    _manager_ids,
    _manager_stats,
    _all_issues,
    _manager_unread_for_admin,
)


async def admin_manager_workspace(manager_id, user):
    if manager_id not in _manager_ids():
        raise DomainError(ErrorCode.NOT_FOUND, "Менеджер не найден")
    all_data = admin_panel_list.list_admin_rows(
        storage.store,
        manager_id=str(manager_id),
        include_closed=True,
        limit=500,
    )
    data = admin_panel_list.list_admin_rows(
        storage.store,
        manager_id=str(manager_id),
        limit=40,
    )
    prefs = workspace(manager_id)["preferences"]
    tasks = []
    for row in data["rows"]:
        status = row["status"]
        if status in ("verify", "review", "payout", "refund", "progress"):
            tasks.append(row)
    transfers = []
    audit = []
    for app in storage.store.applications.values():
        for item in app.manager_panel.get("transfers", []):
            if manager_id in (item.get("from"), item.get("to")):
                transfers.append({**item, "title": app.topic or app.id})
        for item in app.manager_panel.get("audit", []):
            if item.get("manager_id") == manager_id:
                audit.append({**item, "appId": app.id})
    issues = [
        issue for issue in _all_issues() if issue.get("manager") in {manager_id, str(manager_id)}
    ]
    shifts = []
    if settings.manager_shifts_enabled:
        try:
            from bot.manager_shifts import list_shifts

            now = datetime.now(timezone.utc)
            shifts = list_shifts(
                start=now - timedelta(days=7),
                end=now + timedelta(days=21),
                manager_id=manager_id,
            )
        except Exception:
            shifts = []
    stats = _manager_stats(manager_id)
    urgent = stats["verify"] + stats["review"] + stats["payout"]
    return {
        "managerId": str(manager_id),
        "stats": stats,
        "score": stats["apps"] + stats["orders"] + 2 * urgent + 3 * stats["late"],
        "tasks": tasks[:20],
        "applications": [row for row in all_data["rows"] if row["kind"] == "app"],
        "orders": [row for row in all_data["rows"] if row["kind"] == "order"],
        "transfers": transfers[:50],
        "handoffs": manager_handoffs.list_handoffs(storage.store, manager_id=manager_id)[:30],
        "shifts": shifts,
        "issues": issues,
        "audit": audit[:50],
        "reconcile": list(prefs.get("reconcile") or []),
        "unread": _manager_unread_for_admin(manager_id),
    }


async def admin_get_executor(executor_id, user):
    if storage.store.get_role(executor_id) != "executor":
        raise DomainError(ErrorCode.NOT_FOUND, "Исполнитель не найден")
    from bot.audit import record_login_view

    record_login_view(
        storage.store,
        actor_id=user.telegram_id,
        actor_role="administrator",
        target_user_id=executor_id,
        reason="Просмотр профиля исполнителя",
        source="admin_panel",
    )
    storage.store.save()
    meta = storage.store.admin_executor_meta.get(str(executor_id)) or {}
    paused = executor_id in storage.store.executor_paused
    active = []
    for app in storage.store.applications.values():
        order = storage.store.order_for_application(app.id)
        if not order or order.executor_telegram_id != executor_id:
            continue
        if panel.row_status(storage.store, app, order) == "closed":
            continue
        active.append(admin_panel_list.admin_summary_row(storage.store, app))
    paid_kopecks = sum(
        int(item.get("amount_kopecks") or 0)
        for item in storage.store.executor_payouts
        if int(item.get("executor_id") or 0) == executor_id and item.get("status") == "paid"
    )
    return {
        "id": str(executor_id),
        "special": meta.get("special") or "",
        "workLimit": int(meta.get("work_limit") or 0),
        "competence": int(meta.get("competence") or 3),
        "rating": float(meta.get("rating") or 3.0),
        "disciplines": list(meta.get("disciplines") or []),
        "paused": paused,
        "pausedUntil": meta.get("paused_until"),
        "pauseReason": meta.get("pause_reason") or "",
        "offerStats": dict(meta.get("offer_stats") or {}),
        "activeWorks": len(active),
        "active": active,
        "paidKopecks": paid_kopecks,
    }


async def admin_put_executor(executor_id, body, user):
    if storage.store.get_role(executor_id) != "executor":
        raise DomainError(ErrorCode.NOT_FOUND, "Исполнитель не найден")
    meta = dict(storage.store.admin_executor_meta.get(str(executor_id)) or {})
    before = {
        "paused": executor_id in storage.store.executor_paused,
        "work_limit": meta.get("work_limit"),
        "competence": meta.get("competence"),
        "rating": meta.get("rating"),
        "disciplines": list(meta.get("disciplines") or []),
    }
    meta.update(
        {
            "special": body.special.strip(),
            "work_limit": body.work_limit,
            "competence": body.competence,
            "rating": body.rating,
            "disciplines": [value.strip() for value in body.disciplines if value.strip()],
        }
    )
    paused = set(storage.store.executor_paused)
    if body.paused:
        paused.add(executor_id)
    else:
        paused.discard(executor_id)
        meta.pop("paused_until", None)
        meta.pop("pause_reason", None)
        stats = dict(meta.get("offer_stats") or {})
        stats["consecutive_misses"] = 0
        meta["offer_stats"] = stats
    storage.store.admin_executor_meta[str(executor_id)] = meta
    storage.store.executor_paused = sorted(paused)
    from bot.audit import record_audit

    record_audit(
        storage.store,
        action="executor.settings_changed",
        entity_type="executor",
        entity_id=str(executor_id),
        actor_id=user.telegram_id,
        actor_role="administrator",
        old_value=before,
        new_value={
            "paused": executor_id in paused,
            "work_limit": meta.get("work_limit"),
            "competence": meta.get("competence"),
            "rating": meta.get("rating"),
            "disciplines": list(meta.get("disciplines") or []),
        },
        reason="Изменение настроек исполнителя",
        source="admin_panel",
    )
    storage.store.save()
    return await admin_get_executor(executor_id, user)


async def admin_executor_invite(body, user):
    try:
        return create_invitation(
            actor_id=user.telegram_id,
            role="executor",
            name=body.name,
            bound_id=body.bound_id,
            ttl_hours=body.ttl_hours,
            note=body.note,
        )
    except StaffAccessError as exc:
        code = (
            ErrorCode.FORBIDDEN
            if exc.code == "FORBIDDEN"
            else ErrorCode.UNAVAILABLE
            if exc.code == "UNAVAILABLE"
            else ErrorCode.VALIDATION_ERROR
        )
        raise DomainError(code, exc.message) from exc
