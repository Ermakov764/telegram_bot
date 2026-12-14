"""Administrative workflows separated from HTTP routing."""

from __future__ import annotations
from uuid import uuid4
from bot import admin_panel_list, manager_panel as panel, storage
from bot import manager_handoffs
from bot.config import settings
from bot.manager_workspace_api import workspace
from bot.storage import utc_now_iso
from bot.staff_access import is_owner

from bot.domain_errors import DomainError, ErrorCode
from bot.admin_panel_support import (
    _manager_ids,
    _executor_stats,
    _manager_stats,
    admin_reassign,
    _all_issues,
    _find_issue,
    _manager_unread_for_admin,
    _admin_notices,
)


async def get_bootstrap(user):
    st = storage.store
    managers = [
        {
            "id": str(mid),
            "name": f"Менеджер {mid}",
            **_manager_stats(mid),
        }
        for mid in _manager_ids()
    ]
    for manager in managers:
        urgent = manager["verify"] + manager["review"] + manager["payout"]
        manager["urgent"] = urgent
        manager["score"] = manager["apps"] + manager["orders"] + 2 * urgent + 3 * manager["late"]
        manager["scoreReason"] = (
            f"{manager['apps']} заявок + {manager['orders']} заказов, "
            f"{urgent} срочных задач, {manager['late']} просрочек"
        )
    recommended = min(managers, key=lambda item: (item["score"], int(item["id"])), default=None)
    unread = sum(_manager_unread_for_admin(int(mid["id"])) for mid in managers)
    notices = _admin_notices(user.telegram_id)
    summary = admin_panel_list.list_admin_rows(st, limit=1)
    reconcile = 0
    for uid in managers:
        prefs = workspace(int(uid["id"]))["preferences"]
        reconcile += len(prefs.get("reconcile") or [])
    return {
        "admin": {"id": str(user.telegram_id), "name": f"Администратор {user.telegram_id}"},
        "owner": is_owner(user.telegram_id),
        "botUsername": settings.bot_username.lstrip("@"),
        "managers": managers,
        "recommendedManagerId": recommended["id"] if recommended else "",
        "recommendedReason": recommended["scoreReason"] if recommended else "",
        "executors": _executor_stats(),
        "adminUnread": unread,
        "noticesUnread": sum(1 for notice in notices if not notice.get("read")),
        "handoffsPending": len(manager_handoffs.pending_admin(st)),
        "reconcilePending": reconcile,
        "reconcileIds": sorted(admin_panel_list._reconcile_ids(st)),
        "counts": {
            **summary["counts"],
            "reconcile": len(admin_panel_list._reconcile_ids(st)),
        },
        "statusLabels": admin_panel_list.STATUS_LABELS,
    }


async def admin_requests(
    kind, free, assigned, manager_id, status, search, include_closed, view, offset, limit, user
):
    data = admin_panel_list.list_admin_rows(
        storage.store,
        kind=kind,
        free_only=free,
        assigned_only=assigned,
        manager_id=manager_id,
        status=status,
        search=search,
        include_closed=include_closed,
        offset=0 if view == "board" else offset,
        limit=500 if view == "board" else limit,
    )
    if view == "board":
        data["lanes"] = admin_panel_list.board_lanes(data["rows"])
    return data


async def admin_request_detail(app_id, user):
    app = storage.store.applications.get(app_id)
    if not app:
        raise DomainError(ErrorCode.NOT_FOUND, "Заявка не найдена")
    assigned = panel.owner(storage.store, app)
    viewer = assigned or user.telegram_id
    row, files, messages, notes = panel.row_projection(storage.store, app, viewer, admin_view=True)
    row["owner"] = assigned is not None
    row["adminView"] = True
    file_refs = [
        {
            "id": fid,
            "name": meta.get("name") or fid,
            "category": meta.get("category") or "file",
        }
        for fid, meta in files.items()
    ]
    admin_notes = list(app.manager_panel.get("notes", []))
    return {
        "row": row,
        "version": panel.revision(storage.store, app),
        "notes": notes,
        "adminNotes": admin_notes,
        "files": file_refs,
        "transfers": app.manager_panel.get("transfers", []),
        "audit": app.manager_panel.get("audit", []),
    }


async def admin_assign(app_id, body, user):
    from bot.app_locks import application_lock

    async with application_lock(app_id):
        app = storage.store.applications.get(app_id)
        if not app:
            raise DomainError(ErrorCode.NOT_FOUND, "Заявка не найдена")
        if (
            body.expected_version is not None
            and panel.revision(storage.store, app) != body.expected_version
        ):
            raise DomainError(
                ErrorCode.CONFLICT, "Запись изменилась. Обновите карточку перед повтором"
            )
        from_id = panel.owner(storage.store, app)
        if from_id is not None and from_id == body.manager_id:
            raise DomainError(ErrorCode.CONFLICT, "Менеджер уже назначен")
        admin_reassign(
            app,
            to_id=body.manager_id,
            reason=body.reason.strip(),
            actor_id=user.telegram_id,
            from_id=from_id,
        )
        storage.store.save()
        return admin_panel_list.admin_summary_row(storage.store, app)


async def admin_bulk_transfer(body, user):
    reason = body.reason.strip()
    results = []
    from bot.app_locks import application_lock

    for item in body.items:
        async with application_lock(item.id):
            app = storage.store.applications.get(item.id)
            if not app:
                results.append({"id": item.id, "ok": False, "error": "Не найдено"})
                continue
            from_id = panel.owner(storage.store, app)
            if (panel.revision(storage.store, app) != item.expected_version
                    or from_id != item.expected_manager_id):
                results.append({"id": item.id, "ok": False, "code": ErrorCode.CONFLICT,
                                "error": "Ответственный или версия изменились. Обновите список"})
                continue
            reconcile = (
                workspace(from_id).get("preferences", {}).get("reconcile", []) if from_id else []
            )
            if item.id in reconcile and not body.reconcile_ack:
                results.append(
                    {"id": item.id, "ok": False, "error": "Подтвердите финансовую сверку"}
                )
                continue
            if from_id == item.manager_id:
                results.append({"id": item.id, "ok": False, "error": "Уже у этого менеджера"})
                continue
            try:
                admin_reassign(
                    app,
                    to_id=item.manager_id,
                    reason=reason,
                    actor_id=user.telegram_id,
                    from_id=from_id,
                )
                if item.id in reconcile:
                    previous = workspace(from_id)["preferences"]
                    previous["reconcile"] = [value for value in reconcile if value != item.id]
                    target = workspace(item.manager_id)["preferences"]
                    target["reconcile"] = list(set(target.get("reconcile", [])) | {item.id})
                results.append({"id": item.id, "ok": True})
            except DomainError as exc:
                results.append({"id": item.id, "ok": False, "error": exc.message})
    storage.store.save()
    return {"results": results}


async def admin_issues(user):
    return {"issues": _all_issues()}


async def admin_update_issue(issue_id, body, user):
    found = _find_issue(issue_id)
    if not found:
        raise DomainError(ErrorCode.NOT_FOUND, "Обращение не найдено")
    uid, issue = found
    new_state = body.state.strip()
    if issue.get("state") == "Передано суперпользователю" and new_state in (
        "Закрыто",
        "Решено",
    ):
        raise DomainError(ErrorCode.CONFLICT, "Эскалированное обращение закрывает владелец")
    issue["state"] = new_state
    issue.setdefault("messages", []).append(
        {
            "who": "Администратор",
            "text": body.text.strip(),
            "time": utc_now_iso(),
        }
    )
    storage.store.save()
    return issue


async def admin_request_reconcile(body, user):
    app = storage.store.applications.get(body.row)
    if not app:
        raise DomainError(ErrorCode.NOT_FOUND, "Заявка не найдена")
    assigned = panel.owner(storage.store, app)
    if not assigned:
        raise DomainError(ErrorCode.CONFLICT, "Сначала назначьте ответственного")
    data = workspace(assigned)
    reconcile = set(data["preferences"].get("reconcile") or [])
    reconcile.add(body.row)
    data["preferences"]["reconcile"] = list(reconcile)
    storage.store.save()
    return {"row": body.row, "managerId": str(assigned)}


async def admin_create_dispute(body, user):
    if body.row and body.row not in storage.store.applications:
        raise DomainError(ErrorCode.NOT_FOUND, "Заявка не найдена")
    dispute = {
        "id": uuid4().hex,
        "kind": "admin",
        "title": body.title.strip(),
        "row": body.row.strip(),
        "state": "На рассмотрении",
        "manager": "",
        "messages": [
            {
                "who": "Администратор",
                "text": body.text.strip(),
                "time": utc_now_iso(),
            }
        ],
    }
    storage.store.admin_disputes.append(dispute)
    storage.store.save()
    return dispute


async def admin_escalate_issue(issue_id, body, user):
    found = _find_issue(issue_id)
    if not found:
        raise DomainError(ErrorCode.NOT_FOUND, "Обращение не найдено")
    _uid, issue = found
    issue["state"] = "Передано суперпользователю"
    note = body.text.strip() or "Эскалация без комментария"
    storage.store.admin_owner_thread.append(
        {
            "issueId": issue_id,
            "row": issue.get("row") or "",
            "who": str(user.telegram_id),
            "text": f"{issue.get('title')}: {note}",
            "time": utc_now_iso(),
        }
    )
    issue.setdefault("messages", []).append(
        {
            "who": "Администратор",
            "text": f"Передано суперпользователю. {note}",
            "time": utc_now_iso(),
        }
    )
    storage.store.save()
    return issue


async def admin_request_note(app_id, body, user):
    app = storage.store.applications.get(app_id)
    if not app:
        raise DomainError(ErrorCode.NOT_FOUND, "Заявка не найдена")
    note = {
        "text": body.text.strip(),
        "author": f"admin:{user.telegram_id}",
        "at": utc_now_iso(),
    }
    app.manager_panel.setdefault("notes", []).append(note)
    panel.audit(app, user.telegram_id, f"Заметка администратора: {body.text.strip()[:120]}")
    storage.store.save()
    return note


async def admin_search(q, user):
    from bot.manager_panel import file_catalog

    query = (q or "").strip().lower()
    rows = admin_panel_list.list_admin_rows(storage.store, limit=500, search=query)
    managers = [
        {"id": str(mid), "name": f"Менеджер {mid}"}
        for mid in _manager_ids()
        if not query or query in f"менеджер {mid}"
    ]
    files: list[dict] = []
    if query:
        for app in storage.store.applications.values():
            catalog = file_catalog(storage.store, app)
            for fid, meta in catalog.items():
                name = (meta.get("name") or fid).lower()
                if query in name:
                    files.append(
                        {
                            "id": fid,
                            "name": meta.get("name") or fid,
                            "appId": app.id,
                            "label": meta.get("category") or "file",
                        }
                    )
    return {"rows": rows["rows"][:40], "managers": managers[:20], "files": files[:30]}


async def admin_get_conversation(app_id, role, after, limit, user):
    app = storage.store.applications.get(app_id)
    if not app:
        raise DomainError(ErrorCode.NOT_FOUND, "Заявка не найдена")
    if role not in ("customer", "executor"):
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Укажите собеседника")
    assigned = panel.owner(storage.store, app) or user.telegram_id
    return panel.conversation_bundle(storage.store, app, assigned, role, after=after, limit=limit)
