"""Shared administrative access and list projections."""

from __future__ import annotations
from bot.domain_errors import DomainError, ErrorCode
from bot import admin_panel_list, manager_panel as panel, storage
from bot import manager_handoffs
from bot.config import settings
from bot.manager_workspace_api import workspace
from bot.storage import utc_now_iso


def _manager_ids() -> list[int]:
    return sorted(settings.manager_ids())


def _executor_stats() -> list[dict]:
    people = []
    for uid in sorted(settings.executor_ids()):
        if storage.store.get_role(uid) != "executor":
            continue
        paused = uid in storage.store.executor_paused
        active_work = 0
        for app in storage.store.applications.values():
            order = storage.store.order_for_application(app.id)
            if not order or order.executor_telegram_id != uid:
                continue
            if panel.row_status(storage.store, app, order) != "closed":
                active_work += 1
        meta = storage.store.admin_executor_meta.get(str(uid)) or {}
        people.append(
            {
                "id": str(uid),
                "name": f"Исполнитель {uid}",
                "state": "paused" if paused else "ready",
                "activeWorks": active_work,
                "special": meta.get("special") or "",
                "workLimit": int(meta.get("work_limit") or 0),
            }
        )
    return people


def _manager_stats(mid: int) -> dict:
    apps = 0
    orders = 0
    verify = 0
    review = 0
    payout = 0
    late = 0
    for app in storage.store.applications.values():
        assigned = panel.owner(storage.store, app)
        if assigned != mid:
            continue
        row = admin_panel_list.admin_summary_row(storage.store, app)
        if row["kind"] == "app" and row["status"] != "closed":
            apps += 1
        if row["kind"] == "order" and row["status"] != "closed":
            orders += 1
        if row["status"] == "verify":
            verify += 1
        if row["status"] == "review":
            review += 1
        if row["status"] in ("payout", "refund"):
            payout += 1
        if row.get("late"):
            late += 1
    return {
        "apps": apps,
        "orders": orders,
        "late": late,
        "verify": verify,
        "review": review,
        "payout": payout,
    }


def admin_reassign(
    app,
    *,
    to_id: int,
    reason: str,
    actor_id: int,
    from_id: int | None,
) -> None:
    managers = _manager_ids()
    if to_id not in managers:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Менеджер недоступен")
    order = storage.store.order_for_application(app.id)
    if from_id is None:
        ok, err = storage.store.claim_application(app.id, to_id)
        if not ok:
            if err == "TASK_ALREADY_CLAIMED":
                raise DomainError(ErrorCode.CONFLICT, "Заявку уже взял другой менеджер")
            raise DomainError(ErrorCode.CONFLICT, "Заявка недоступна для назначения")
    else:
        for task in storage.store.work_tasks.values():
            if task.entity_id in {app.id, order.id if order else None} and task.status in {
                "queued",
                "claimed",
            }:
                task.claimed_by = to_id
                task.status = "claimed"
                task.updated_at = utc_now_iso()
    app.manager_panel.setdefault("transfers", []).append(
        {
            "from": from_id,
            "to": to_id,
            "reason": reason,
            "time": utc_now_iso(),
            "by_admin": actor_id,
        }
    )
    app.manager_panel["owner_id"] = to_id
    app.manager_panel.pop("admin_orphan", None)
    if order:
        order.manager_telegram_id = to_id
    app.manager_panel.pop("quote_draft", None)
    from bot.notification_access import cancel_pending_for_application

    cancel_pending_for_application(
        application_id=app.id,
        order_id=order.id if order else None,
        keep_recipient=to_id,
        role="manager",
        reason="assignment_changed",
    )
    label_from = f"менеджер {from_id}" if from_id else "без ответственного"
    panel.audit(app, actor_id, f"Администратор: {label_from} → {to_id}. {reason}")


def _all_issues() -> list[dict]:
    out: list[dict] = []
    for uid, data in storage.store.manager_workspace.items():
        for issue in data.get("issues", []):
            out.append({**issue, "manager": uid, "kind": "manager"})
    for issue in storage.store.admin_disputes:
        out.append({**issue, "kind": issue.get("kind") or "admin"})
    out.sort(key=lambda x: x.get("messages", [{}])[-1].get("time", ""), reverse=True)
    return out


def _find_issue(issue_id: str) -> tuple[str | None, dict] | None:
    for issue in storage.store.admin_disputes:
        if issue["id"] == issue_id:
            return None, issue
    for uid, data in storage.store.manager_workspace.items():
        for issue in data.get("issues", []):
            if issue["id"] == issue_id:
                return uid, issue
    return None


def _manager_unread_for_admin(mid: int) -> int:
    return sum(not m.get("read") and m["sender"] == mid for m in workspace(mid).get("messages", []))


def _admin_notices(user_id: int) -> list[dict]:
    """Derived operational signal centre; read state never resolves a signal."""
    st = storage.store
    reads = set((getattr(st, "admin_notice_reads", {}) or {}).get(str(user_id)) or [])
    data = admin_panel_list.list_admin_rows(st, limit=500)
    notices: list[dict] = []
    for row in data.get("rows") or []:
        signals = row.get("signals") or []
        if not signals:
            continue
        notices.append(_row_notice(st, row, signals, reads))
    for issue in _all_issues():
        if issue.get("state") in {"Решено", "Закрыто"}:
            continue
        last = (issue.get("messages") or [{}])[-1]
        notice_id = f"issue:{issue['id']}:{issue.get('state')}"
        notices.append(
            {
                "id": notice_id,
                "type": "dispute",
                "title": f"Обращение {issue.get('id', '')[:8]}: {issue.get('title') or 'без темы'}",
                "text": last.get("text") or issue.get("state") or "",
                "row": issue.get("row") or "",
                "object": issue.get("id") or "",
                "managerId": "",
                "time": last.get("time") or "",
                "due": "",
                "priority": 1,
                "action": "issue",
                "read": notice_id in reads,
            }
        )
    for handoff in manager_handoffs.pending_admin(st):
        notice_id = f"handoff:{handoff['id']}:{handoff.get('version', 1)}"
        notices.append(
            {
                "id": notice_id,
                "type": "handoff",
                "title": "Передача ожидает принятия",
                "text": f"{handoff['from_manager_id']} → {handoff['to_manager_id']}. {handoff.get('reason') or ''}",
                "row": "",
                "object": handoff["id"],
                "managerId": handoff.get("to_manager_id") or "",
                "time": handoff.get("created_at") or "",
                "due": "",
                "priority": 1,
                "action": "handoffs",
                "read": notice_id in reads,
            }
        )
    notices.sort(key=lambda item: str(item.get("time") or ""), reverse=True)
    notices.sort(key=lambda item: int(item.get("priority") or 9))
    return notices


def _row_notice(st, row, signals, reads):
    codes = [str(signal.get("code")) for signal in signals]
    kind = (
        "finance"
        if "fin" in codes
        else "late"
        if "late" in codes
        else "unassigned"
        if "free" in codes or "orphan" in codes
        else "attention"
    )
    notice_id = f"row:{row['id']}:{row.get('status')}:{','.join(sorted(codes))}"
    labels = [str(signal.get("label")) for signal in signals]
    return {
        "id": notice_id,
        "type": kind,
        "title": labels[0] if labels else "Требует внимания",
        "text": " · ".join(labels),
        "row": row["id"],
        "object": row.get("displayId") or row["id"],
        "managerId": row.get("managerId"),
        "time": st.applications[row["id"]].created_at if row["id"] in st.applications else "",
        "due": row.get("due") or "",
        "priority": 0 if kind in {"finance", "late"} else 1,
        "action": "detail",
        "read": notice_id in reads,
    }
