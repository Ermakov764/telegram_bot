"""Administrator Mini App API (V1.1 production)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from bot import admin_panel_list, global_macros, manager_panel as panel, storage
from bot import manager_handoffs
from bot.config import settings
from bot.manager_workspace_api import workspace
from bot.storage import utc_now_iso
from bot.webapp_auth import WebAppUser, is_administration, parse_init_data
from bot.staff_access import StaffAccessError, create_invitation, is_owner

router = APIRouter(prefix="/api/admin")


async def admin_user(request: Request) -> WebAppUser:
    from bot.webapp_auth import dev_admin_from_headers

    dev = dev_admin_from_headers(dict(request.headers))
    if dev:
        return dev
    from bot.webapp_auth import init_data_from_request as _init_data_from_request

    init_data = _init_data_from_request(request)
    if not init_data:
        raise HTTPException(401, "Нет initData — откройте панель из бота.")
    user = parse_init_data(init_data)
    if not user:
        raise HTTPException(401, "initData не прошёл проверку.")
    if not is_administration(user.telegram_id):
        raise HTTPException(403, "Доступ только для администратора.")
    return user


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
        order = storage.store.order_for_application(app.id)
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
        raise HTTPException(422, "Менеджер недоступен")
    order = storage.store.order_for_application(app.id)
    if from_id is None:
        ok, err = storage.store.claim_application(app.id, to_id)
        if not ok:
            if err == "TASK_ALREADY_CLAIMED":
                raise HTTPException(409, "Заявку уже взял другой менеджер")
            raise HTTPException(409, "Заявка недоступна для назначения")
    else:
        for task in storage.store.work_tasks.values():
            if task.entity_id in {app.id, order.id if order else None} and task.status in {"queued", "claimed"}:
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
    if order:
        order.manager_telegram_id = to_id
    app.manager_panel.pop("quote_draft", None)
    label_from = f"менеджер {from_id}" if from_id else "без ответственного"
    panel.audit(app, actor_id, f"Администратор: {label_from} → {to_id}. {reason}")


class AssignIn(BaseModel):
    manager_id: int = Field(ge=1)
    reason: str = Field(default="Назначение администратором", max_length=1000)
    expected_version: int | None = Field(default=None, ge=1)


class NoticeReadIn(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=500)


class BulkPlanItem(BaseModel):
    id: str = Field(min_length=1, max_length=80)
    manager_id: int = Field(ge=1)


class BulkTransferIn(BaseModel):
    items: list[BulkPlanItem] = Field(min_length=1, max_length=50)
    reason: str = Field(min_length=1, max_length=1000)
    reconcile_ack: bool = False


class IssueUpdateIn(BaseModel):
    state: str = Field(min_length=1, max_length=80)
    text: str = Field(min_length=1, max_length=2000)


class AnnounceIn(BaseModel):
    manager_ids: list[int] = Field(min_length=1, max_length=100)
    text: str = Field(min_length=1, max_length=2000)


class ReconcileIn(BaseModel):
    row: str = Field(min_length=1, max_length=80)


class MacroIn(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    body: str = Field(min_length=1, max_length=4000)
    role: str = Field(pattern="^(customer|executor)$")


class DisputeIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1, max_length=2000)
    row: str = Field(default="", max_length=80)


class EscalateIn(BaseModel):
    text: str = Field(default="", max_length=2000)


class ExecutorMetaIn(BaseModel):
    special: str = Field(default="", max_length=200)
    work_limit: int = Field(default=0, ge=0, le=99)
    competence: int = Field(default=3, ge=1, le=5)
    rating: float = Field(default=3.0, ge=1.0, le=5.0)
    disciplines: list[str] = Field(default_factory=list, max_length=100)
    paused: bool = False


class PayoutAdjustmentIn(BaseModel):
    kind: str = Field(pattern="^(checks|penalties|paid_edits|bonuses|compensations|adjustment)$")
    amount_kopecks: int = Field(ge=-100_000_000, le=100_000_000)
    reason: str = Field(min_length=3, max_length=1000)
    payout_id: str | None = Field(default=None, max_length=64)


class PayoutStatusIn(BaseModel):
    status: str = Field(pattern="^(pending_manager_review|approved_by_admin|ready_for_payment|rejected|cancelled|correction_required)$")
    reason: str = Field(default="", max_length=1000)


class ExecutorInviteIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    bound_id: int | None = Field(default=None, gt=0, lt=2**63)
    ttl_hours: int = 24
    note: str = Field(default="", max_length=500)


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class ExternalMsgIn(BaseModel):
    role: str = Field(pattern="^(customer|executor)$")
    text: str = Field(min_length=1, max_length=4000)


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
    return sum(
        not m.get("read") and m["sender"] == mid
        for m in workspace(mid).get("messages", [])
    )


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
        codes = [str(signal.get("code")) for signal in signals]
        kind = "finance" if "fin" in codes else "late" if "late" in codes else "unassigned" if "free" in codes or "orphan" in codes else "attention"
        notice_id = f"row:{row['id']}:{row.get('status')}:{','.join(sorted(codes))}"
        labels = [str(signal.get("label")) for signal in signals]
        notices.append(
            {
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
        )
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


@router.get("/bootstrap")
async def get_bootstrap(user: WebAppUser = Depends(admin_user)):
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
    recommended = min(
        managers, key=lambda item: (item["score"], int(item["id"])), default=None
    )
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


@router.get("/requests")
async def admin_requests(
    kind: str = "all",
    free: bool = False,
    assigned: bool = False,
    manager_id: str = "all",
    status: str = "all",
    search: str = "",
    include_closed: bool = False,
    view: str = "list",
    offset: int = 0,
    limit: int = 50,
    user: WebAppUser = Depends(admin_user),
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


@router.get("/requests/{app_id}")
async def admin_request_detail(app_id: str, user: WebAppUser = Depends(admin_user)):
    app = storage.store.applications.get(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    assigned = panel.owner(storage.store, app)
    viewer = assigned or user.telegram_id
    row, files, messages, notes = panel.row_projection(
        storage.store, app, viewer, admin_view=True
    )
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


@router.post("/requests/{app_id}/assign")
async def admin_assign(app_id: str, body: AssignIn, user: WebAppUser = Depends(admin_user)):
    from bot.app_locks import application_lock

    async with application_lock(app_id):
        app = storage.store.applications.get(app_id)
        if not app:
            raise HTTPException(404, "Заявка не найдена")
        if body.expected_version is not None and panel.revision(storage.store, app) != body.expected_version:
            raise HTTPException(409, "Запись изменилась. Обновите карточку перед повтором")
        from_id = panel.owner(storage.store, app)
        if from_id is not None and from_id == body.manager_id:
            raise HTTPException(409, "Менеджер уже назначен")
        admin_reassign(
            app,
            to_id=body.manager_id,
            reason=body.reason.strip(),
            actor_id=user.telegram_id,
            from_id=from_id,
        )
        storage.store.save()
        return admin_panel_list.admin_summary_row(storage.store, app)


@router.post("/bulk-transfer")
async def admin_bulk_transfer(body: BulkTransferIn, user: WebAppUser = Depends(admin_user)):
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
            reconcile = workspace(from_id).get("preferences", {}).get("reconcile", []) if from_id else []
            if item.id in reconcile and not body.reconcile_ack:
                results.append({"id": item.id, "ok": False, "error": "Подтвердите финансовую сверку"})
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
            except HTTPException as exc:
                results.append({"id": item.id, "ok": False, "error": exc.detail})
    storage.store.save()
    return {"results": results}


@router.get("/issues")
async def admin_issues(user: WebAppUser = Depends(admin_user)):
    return {"issues": _all_issues()}


@router.post("/issues/{issue_id}")
async def admin_update_issue(
    issue_id: str, body: IssueUpdateIn, user: WebAppUser = Depends(admin_user)
):
    found = _find_issue(issue_id)
    if not found:
        raise HTTPException(404, "Обращение не найдено")
    uid, issue = found
    new_state = body.state.strip()
    if issue.get("state") == "Передано суперпользователю" and new_state in (
        "Закрыто",
        "Решено",
    ):
        raise HTTPException(409, "Эскалированное обращение закрывает владелец")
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


@router.post("/announce")
async def admin_announce(body: AnnounceIn, user: WebAppUser = Depends(admin_user)):
    text = body.text.strip()
    sent = []
    for mid in body.manager_ids:
        if mid not in _manager_ids():
            continue
        data = workspace(mid)
        data.setdefault("messages", []).append(
            {
                "id": uuid4().hex,
                "sender": user.telegram_id,
                "text": f"Рабочее объявление\n{text}",
                "order": "",
                "files": [],
                "read": False,
                "time": utc_now_iso(),
            }
        )
        sent.append(mid)
    storage.store.admin_announcements.append(
        {
            "text": text,
            "to": sent,
            "time": utc_now_iso(),
            "by": user.telegram_id,
        }
    )
    storage.store.save()
    return {"sent": sent}


@router.post("/reconcile")
async def admin_request_reconcile(body: ReconcileIn, user: WebAppUser = Depends(admin_user)):
    app = storage.store.applications.get(body.row)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    assigned = panel.owner(storage.store, app)
    if not assigned:
        raise HTTPException(409, "Сначала назначьте ответственного")
    data = workspace(assigned)
    reconcile = set(data["preferences"].get("reconcile") or [])
    reconcile.add(body.row)
    data["preferences"]["reconcile"] = list(reconcile)
    storage.store.save()
    return {"row": body.row, "managerId": str(assigned)}


@router.get("/analytics")
async def admin_analytics(user: WebAppUser = Depends(admin_user)):
    managers = [
        {"id": str(mid), "name": f"Менеджер {mid}", **_manager_stats(mid)}
        for mid in _manager_ids()
    ]
    max_objects = max((m["apps"] + m["orders"] for m in managers), default=1) or 1
    max_tasks = max((m["verify"] + m["review"] + m["payout"] for m in managers), default=1) or 1
    transfer_count = sum(
        len(app.manager_panel.get("transfers", []))
        for app in storage.store.applications.values()
    )
    return {
        "managers": managers,
        "maxObjects": max_objects,
        "maxTasks": max_tasks,
        "transferCount": transfer_count,
        "openIssues": len(_all_issues()),
    }


@router.get("/macros")
async def admin_list_macros(user: WebAppUser = Depends(admin_user)):
    return {"macros": global_macros.list_global_macros(storage.store)}


@router.post("/macros")
async def admin_create_macro(body: MacroIn, user: WebAppUser = Depends(admin_user)):
    row = global_macros.upsert_global_macro(
        storage.store,
        macro_id=None,
        title=body.title,
        body=body.body,
        role=body.role,
    )
    return {"macro": row}


@router.put("/macros/{macro_id}")
async def admin_update_macro(
    macro_id: str, body: MacroIn, user: WebAppUser = Depends(admin_user)
):
    row = global_macros.upsert_global_macro(
        storage.store,
        macro_id=macro_id,
        title=body.title,
        body=body.body,
        role=body.role,
    )
    if not row:
        raise HTTPException(404, "Макрос не найден")
    return {"macro": row}


@router.delete("/macros/{macro_id}")
async def admin_delete_macro(macro_id: str, user: WebAppUser = Depends(admin_user)):
    if not global_macros.delete_global_macro(storage.store, macro_id):
        raise HTTPException(404, "Макрос не найден")
    return {"ok": True}


class OwnerThreadIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    row: str = Field(default="", max_length=80)


@router.get("/owner-thread")
async def admin_owner_thread(user: WebAppUser = Depends(admin_user)):
    rows = []
    for row in storage.store.admin_owner_thread:
        rows.append({
            "id": f"admin:{row.get('time')}:{row.get('issueId') or ''}",
            "sender": "owner" if row.get("who") == "owner" else "administrator",
            "text": row.get("text") or "", "time": row.get("time") or "",
            "row": row.get("row") or "",
        })
    rows.sort(key=lambda row: str(row.get("time") or ""))
    return {"messages": rows, "owner": is_owner(user.telegram_id)}


@router.post("/owner-thread")
async def admin_send_owner_thread(
    body: OwnerThreadIn, user: WebAppUser = Depends(admin_user),
):
    row = {
        "issueId": f"admin-{uuid4().hex}",
        "who": "administrator",
        "text": body.text.strip(),
        "time": utc_now_iso(),
        "row": body.row,
    }
    storage.store.admin_owner_thread.append(row)
    storage.store.save()
    return {"message": row}


@router.get("/health")
async def admin_health(user: WebAppUser = Depends(admin_user)):
    items = [
        {"name": "CRM Backend", "status": "ok", "detail": "API отвечает"},
        {"name": "PostgreSQL", "status": "optional", "detail": "CRM_DATABASE_URL" if settings.crm_database_url else "не настроен"},
        {"name": "UFS", "status": "disabled" if not settings.ufs_enabled else "unknown", "detail": ""},
    ]
    if settings.ufs_enabled:
        try:
            from bot.ufs_admin_api import _ufs_get

            payload = await asyncio.to_thread(_ufs_get, "/admin/health")
            items[2] = {"name": "UFS", "status": "ok", "detail": str(payload)[:200]}
        except Exception as exc:
            items[2] = {"name": "UFS", "status": "error", "detail": str(exc)[:200]}
    return {"items": items}


@router.get("/notices")
async def admin_notices(
    unread_only: bool = False, user: WebAppUser = Depends(admin_user)
):
    notices = _admin_notices(user.telegram_id)
    if unread_only:
        notices = [notice for notice in notices if not notice.get("read")]
    return {
        "notices": notices,
        "unread": sum(1 for notice in notices if not notice.get("read")),
    }


@router.post("/notices/read")
async def admin_notices_read(
    body: NoticeReadIn, user: WebAppUser = Depends(admin_user)
):
    st = storage.store
    if not hasattr(st, "admin_notice_reads"):
        st.admin_notice_reads = {}
    allowed = {notice["id"] for notice in _admin_notices(user.telegram_id)}
    previous = set((st.admin_notice_reads.get(str(user.telegram_id)) or []))
    st.admin_notice_reads[str(user.telegram_id)] = list(
        (previous | (set(body.ids) & allowed))
    )[-2000:]
    st.save()
    return {
        "ok": True,
        "unread": sum(
            1 for notice in _admin_notices(user.telegram_id) if not notice.get("read")
        ),
    }



@router.get("/journal")
async def admin_journal(limit: int = 120, user: WebAppUser = Depends(admin_user)):
    limit = max(1, min(limit, 300))
    entries: list[dict] = []
    for app in storage.store.applications.values():
        for row in app.manager_panel.get("audit", []):
            entries.append(
                {
                    "at": row.get("at") or "",
                    "appId": app.id,
                    "who": str(row.get("manager_id") or ""),
                    "text": row.get("text") or "",
                    "kind": "audit",
                }
            )
        for row in app.manager_panel.get("transfers", []):
            entries.append(
                {
                    "at": row.get("time") or "",
                    "appId": app.id,
                    "who": str(row.get("by_admin") or row.get("to") or ""),
                    "text": f"Передача {row.get('from')} → {row.get('to')}: {row.get('reason') or ''}",
                    "kind": "transfer",
                }
            )
    for row in storage.store.admin_owner_thread:
        entries.append(
            {
                "at": row.get("time") or "",
                "appId": row.get("row") or "",
                "who": row.get("who") or "owner",
                "text": row.get("text") or "",
                "kind": "owner",
            }
        )
    entries.sort(key=lambda x: x.get("at") or "", reverse=True)
    return {"entries": entries[:limit]}


@router.post("/disputes")
async def admin_create_dispute(body: DisputeIn, user: WebAppUser = Depends(admin_user)):
    if body.row and body.row not in storage.store.applications:
        raise HTTPException(404, "Заявка не найдена")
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


@router.post("/issues/{issue_id}/escalate")
async def admin_escalate_issue(
    issue_id: str, body: EscalateIn, user: WebAppUser = Depends(admin_user)
):
    found = _find_issue(issue_id)
    if not found:
        raise HTTPException(404, "Обращение не найдено")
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


@router.get("/managers/{manager_id}/workspace")
async def admin_manager_workspace(
    manager_id: int, user: WebAppUser = Depends(admin_user)
):
    if manager_id not in _manager_ids():
        raise HTTPException(404, "Менеджер не найден")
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
        issue
        for issue in _all_issues()
        if issue.get("manager") in {manager_id, str(manager_id)}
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


@router.get("/executors/{executor_id}")
async def admin_get_executor(executor_id: int, user: WebAppUser = Depends(admin_user)):
    if storage.store.get_role(executor_id) != "executor":
        raise HTTPException(404, "Исполнитель не найден")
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


@router.put("/executors/{executor_id}")
async def admin_put_executor(
    executor_id: int, body: ExecutorMetaIn, user: WebAppUser = Depends(admin_user)
):
    if storage.store.get_role(executor_id) != "executor":
        raise HTTPException(404, "Исполнитель не найден")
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


@router.post("/executors/invites")
async def admin_executor_invite(
    body: ExecutorInviteIn, user: WebAppUser = Depends(admin_user)
):
    try:
        return create_invitation(
            actor_id=user.telegram_id, role="executor", name=body.name,
            bound_id=body.bound_id, ttl_hours=body.ttl_hours, note=body.note,
        )
    except StaffAccessError as exc:
        status = 403 if exc.code == "FORBIDDEN" else 503 if exc.code == "UNAVAILABLE" else 422
        raise HTTPException(status, exc.message)


@router.post("/requests/{app_id}/notes")
async def admin_request_note(
    app_id: str, body: NoteIn, user: WebAppUser = Depends(admin_user)
):
    app = storage.store.applications.get(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    note = {
        "text": body.text.strip(),
        "author": f"admin:{user.telegram_id}",
        "at": utc_now_iso(),
    }
    app.manager_panel.setdefault("notes", []).append(note)
    panel.audit(app, user.telegram_id, f"Заметка администратора: {body.text.strip()[:120]}")
    storage.store.save()
    return note


@router.post("/requests/{app_id}/external-message")
async def admin_external_message(
    app_id: str, body: ExternalMsgIn, user: WebAppUser = Depends(admin_user)
):
    from bot.manager_panel_commands import message_send

    app = storage.store.applications.get(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    assigned = panel.owner(storage.store, app)
    if not assigned:
        raise HTTPException(409, "Сначала назначьте ответственного менеджера")
    proxy = WebAppUser(telegram_id=assigned, username=None)
    text = body.text.strip()
    if not text.lower().startswith("администратор"):
        text = f"[Администратор] {text}"
    await message_send(
        storage.store,
        app,
        proxy,
        {"role": body.role, "text": text},
    )
    panel.audit(
        app,
        user.telegram_id,
        f"Сообщение в чат ({'заказчик' if body.role == 'customer' else 'исполнитель'})",
    )
    storage.store.save()
    return {"ok": True}


class FinanceNoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class SettingsIn(BaseModel):
    categories: list[str] = Field(default_factory=list, max_length=50)
    reasons: list[str] = Field(default_factory=list, max_length=50)
    tariffs: list[dict] = Field(default_factory=list, max_length=20)
    threshold: int = Field(default=30, ge=1, le=1440)
    bot_welcome: str = Field(default="", max_length=2000)
    parameters: dict[str, int] = Field(default_factory=dict)
    expected_version: int | None = Field(default=None, ge=0)
    reason: str = Field(default="Рабочие настройки", max_length=500)


class SettingsPatchIn(BaseModel):
    value: int
    reason: str = Field(default="Изменение параметра", max_length=500)


@router.get("/finance/operations")
async def admin_finance_operations(
    manager_id: str = "all",
    kind: str = "all",
    search: str = "",
    user: WebAppUser = Depends(admin_user),
):
    ops = admin_panel_list.finance_operations(
        storage.store, manager_id=manager_id, kind=kind
    )
    q = (search or "").strip().lower()
    if q:
        ops = [
            item
            for item in ops
            if q
            in " ".join(
                [
                    item["appId"],
                    item["row"].get("title") or "",
                    item["row"].get("managerId") or "",
                    item["state"],
                ]
            ).lower()
        ]
    return {"operations": ops, "typeLabels": admin_panel_list.FINANCE_TYPE_LABELS}


@router.get("/search")
async def admin_search(q: str = "", user: WebAppUser = Depends(admin_user)):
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


@router.get("/settings")
async def admin_get_settings(user: WebAppUser = Depends(admin_user)):
    defaults = {
        "categories": ["Консультация", "Проектная работа", "Разработка", "Аналитика"],
        "reasons": [
            "Не устроила стоимость",
            "Не подошли сроки",
            "Заказчик перестал отвечать",
            "Не найден исполнитель",
            "Заказчик отказался",
            "Другое",
        ],
        "tariffs": [
            {"code": "lab", "name": "Лабораторная", "price": 1500},
            {"code": "practice", "name": "Практика", "price": 2000},
            {"code": "coursework", "name": "Курсовая", "price": 5000, "page_price_rub": 0},
            {"code": "thesis_higher", "name": "Диплом ВО", "price": 15000},
            {"code": "article_rinc", "name": "Статья РИНЦ", "price": 6000},
            {"code": "formatting", "name": "Оформление", "price": 800, "page_price_rub": 20},
        ],
        "threshold": 30,
        "bot_welcome": "Добро пожаловать! Выберите режим работы.",
    }
    stored = dict(storage.store.admin_settings or {})
    version = int(stored.pop("_version", 0) or 0)
    public = {key: value for key, value in stored.items() if not key.startswith("_")}
    audit = list(reversed((getattr(storage.store, "admin_settings_audit", []) or [])[-20:]))
    return {**defaults, **public, "version": version, "audit": audit}


@router.put("/settings")
async def admin_put_settings(body: SettingsIn, user: WebAppUser = Depends(admin_user)):
    st = storage.store
    current = dict(st.admin_settings or {})
    version = int(current.get("_version", 0) or 0)
    if body.expected_version is not None and body.expected_version != version:
        raise HTTPException(409, "Настройки изменились. Обновите экран перед повтором")
    before = {key: value for key, value in current.items() if not key.startswith("_")}
    payload = {
        "categories": body.categories[:50],
        "reasons": body.reasons[:50],
        "tariffs": body.tariffs[:20],
        "threshold": body.threshold,
        "bot_welcome": body.bot_welcome.strip(),
        "parameters": dict(body.parameters or (current.get("parameters") or {})),
        "_version": version + 1,
    }
    st.admin_settings = payload
    if not hasattr(st, "admin_settings_audit"):
        st.admin_settings_audit = []
    st.admin_settings_audit.append(
        {
            "at": utc_now_iso(),
            "actor_id": str(user.telegram_id),
            "version": version + 1,
            "reason": body.reason.strip(),
            "before": before,
            "after": {
                "categories": payload["categories"],
                "reasons": payload["reasons"],
                "tariffs": payload["tariffs"],
                "threshold": payload["threshold"],
                "bot_welcome": payload["bot_welcome"],
            },
        }
    )
    st.admin_settings_audit = st.admin_settings_audit[-500:]
    versions = getattr(st, "settings_versions", None)
    if versions is None:
        versions = []
        st.settings_versions = versions
    versions.append(
        {
            "id": uuid4().hex,
            "version": version + 1,
            "at": utc_now_iso(),
            "actor_id": str(user.telegram_id),
            "reason": body.reason.strip(),
            "before": before,
            "after": {
                key: value for key, value in payload.items() if not key.startswith("_")
            },
        }
    )
    st.settings_versions = versions[-500:]
    st.save()
    return {**{key: value for key, value in payload.items() if not key.startswith("_")}, "version": version + 1}


@router.get("/settings/registry")
async def admin_settings_registry(user: WebAppUser = Depends(admin_user)):
    from bot.pricing import registry

    return registry(storage.store)


@router.patch("/settings/{key}")
async def admin_patch_setting(
    key: str,
    body: SettingsPatchIn,
    user: WebAppUser = Depends(admin_user),
):
    from bot.pricing import update_parameters

    try:
        snapshot = update_parameters(
            storage.store, {key: body.value},
            actor_id=user.telegram_id, reason=body.reason,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    storage.store.save()
    return {"ok": True, "key": key, "snapshot": snapshot}


@router.get("/audit")
async def admin_audit(
    entity_type: str = "",
    entity_id: str = "",
    action: str = "",
    limit: int = 200,
    user: WebAppUser = Depends(admin_user),
):
    from bot.audit import audit_rows, verify_audit_chain

    ok, message = verify_audit_chain(storage.store)
    return {
        "rows": audit_rows(
            storage.store, entity_type=entity_type, entity_id=entity_id,
            action=action, limit=limit,
        ),
        "status_history": list(getattr(storage.store, "status_history", [])[-limit:][::-1]),
        "login_view_log": list(getattr(storage.store, "login_view_log", [])[-limit:][::-1]),
        "file_access_logs": list(getattr(storage.store, "file_access_logs", [])[-limit:][::-1]),
        "task_events": list(getattr(storage.store, "task_events", [])[-limit:][::-1]),
        "integrity": {"ok": ok, "message": message},
    }


@router.get("/payouts")
async def admin_payouts(user: WebAppUser = Depends(admin_user)):
    rows = []
    for payout in reversed(storage.store.executor_payouts[-200:]):
        statement = payout.get("statement_payload") or payout.get("statement") or {}
        rows.append(
            {
                "payout_id": payout.get("id"),
                "order_id": payout.get("order_id"),
                "executor_id": payout.get("executor_id"),
                "status": payout.get("status"),
                "amount_kopecks": payout.get("amount_kopecks"),
                "statement": statement,
            }
        )
    return {"rows": rows}


@router.get("/payouts/{order_id}")
async def admin_payout_statement(order_id: str, user: WebAppUser = Depends(admin_user)):
    statement = storage.store.payout_statement(order_id)
    if not statement:
        raise HTTPException(404, "Ведомость не найдена")
    return statement


@router.post("/payouts/{order_id}/adjustments")
async def admin_payout_adjustment(
    order_id: str,
    body: PayoutAdjustmentIn,
    user: WebAppUser = Depends(admin_user),
):
    statement, error = storage.store.add_payout_adjustment(
        order_id, body.kind, body.amount_kopecks, body.reason,
        actor_id=user.telegram_id, actor_role="administrator",
        payout_id=body.payout_id,
    )
    if not statement:
        raise HTTPException(409, error or "Корректировка недоступна")
    return statement


@router.post("/payouts/{order_id}/status")
async def admin_payout_status(
    order_id: str,
    body: PayoutStatusIn,
    user: WebAppUser = Depends(admin_user),
):
    statement, error = storage.store.set_payout_statement_status(
        order_id, body.status, actor_id=user.telegram_id,
        actor_role="administrator", reason=body.reason,
    )
    if not statement:
        raise HTTPException(409, error or "Смена статуса недоступна")
    return statement


@router.get("/announcements")
async def admin_list_announcements(user: WebAppUser = Depends(admin_user)):
    return {"announcements": list(reversed(storage.store.admin_announcements[-50:]))}


@router.post("/finance/{app_id}/note")
async def admin_finance_note(
    app_id: str, body: FinanceNoteIn, user: WebAppUser = Depends(admin_user)
):
    storage.store.admin_finance_notes[app_id] = body.text.strip()
    app = storage.store.applications.get(app_id)
    if app:
        panel.audit(app, user.telegram_id, f"Комментарий к сверке: {body.text.strip()[:120]}")
    storage.store.save()
    return {"ok": True, "text": body.text.strip()}


@router.get("/requests/{app_id}/finance")
async def admin_request_finance(app_id: str, user: WebAppUser = Depends(admin_user)):
    from bot.manager_panel import file_catalog

    app = storage.store.applications.get(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    order = storage.store.order_for_application(app.id)
    assigned = panel.owner(storage.store, app) or user.telegram_id
    row, _, _, _ = panel.row_projection(
        storage.store, app, assigned, admin_view=True
    )
    catalog = file_catalog(storage.store, app)
    receipts = [
        {
            "id": key,
            "name": meta.get("name") or key,
            "category": meta.get("category"),
            "size": int(meta.get("size") or 0),
        }
        for key, meta in catalog.items()
        if meta.get("category") == "payment"
    ]
    stages = []
    for index, stage in enumerate(app.payment_stages or []):
        stages.append(
            {
                "index": index,
                "name": stage.get("name") or f"Этап {index + 1}",
                "price": stage.get("price_rub") or 0,
                "paid": bool(stage.get("paid_at")),
                "paidOut": bool(stage.get("paid_out_at")),
            }
        )
    return {
        "row": {
            "id": app.id,
            "status": row.get("status"),
            "statusLabel": admin_panel_list.STATUS_LABELS.get(row.get("status"), row.get("status")),
            "amount": row.get("amount") or 0,
            "managerId": row.get("managerId"),
        },
        "receipts": receipts,
        "stages": stages,
        "orderStatus": order.status if order else None,
        "verifyOpen": storage.store.has_open_payment_verify(app.id),
        "financeNote": (getattr(storage.store, "admin_finance_notes", {}) or {}).get(app.id, ""),
    }


@router.get("/chat/threads")
async def admin_chat_threads(user: WebAppUser = Depends(admin_user)):
    threads = []
    for mid in _manager_ids():
        data = workspace(mid)
        msgs = data.get("messages", [])
        if not msgs:
            continue
        threads.append(
            {
                "id": str(mid),
                "count": len(msgs),
                "last": msgs[-1]["time"],
                "unread": _manager_unread_for_admin(mid),
            }
        )
    threads.sort(key=lambda x: x["last"], reverse=True)
    return {"threads": threads}


@router.get("/chat/threads/{manager_id}")
async def admin_chat_thread(manager_id: int, user: WebAppUser = Depends(admin_user)):
    if manager_id not in _manager_ids():
        raise HTTPException(404, "Менеджер не найден")
    from bot.manager_workspace_api import thread_messages

    return {"messages": thread_messages(manager_id, user.telegram_id)}


@router.post("/chat/threads/{manager_id}")
async def admin_chat_send(
    manager_id: int,
    text: str = Form(""),
    order: str = Form(""),
    key: str = Form(...),
    reply_to: str = Form(""),
    files: list[UploadFile] = File(default=[]),
    user: WebAppUser = Depends(admin_user),
):
    from bot.manager_workspace_api import send_message

    if manager_id not in _manager_ids():
        raise HTTPException(404, "Менеджер не найден")
    return await send_message(manager_id, user, text, order, key, files, reply_to)


@router.get("/chat/files/{file_id}")
async def admin_chat_file(file_id: str, user: WebAppUser = Depends(admin_user)):
    for mid in _manager_ids():
        for message in workspace(mid).get("messages", []):
            for file in message.get("files", []):
                if file["id"] == file_id:
                    path = storage.DATA_DIR / "staff-files" / file_id
                    if not path.is_file():
                        raise HTTPException(404, "Файл отсутствует")
                    return FileResponse(
                        path,
                        filename=file["name"],
                        media_type="application/octet-stream",
                        headers={"Cache-Control": "no-store"},
                    )
    raise HTTPException(404, "Файл недоступен")


@router.get("/requests/{app_id}/conversation")
async def admin_get_conversation(
    app_id: str,
    role: str = "customer",
    after: str = "",
    limit: int = 80,
    user: WebAppUser = Depends(admin_user),
):
    app = storage.store.applications.get(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    if role not in ("customer", "executor"):
        raise HTTPException(422, "Укажите собеседника")
    assigned = panel.owner(storage.store, app) or user.telegram_id
    return panel.conversation_bundle(
        storage.store, app, assigned, role, after=after, limit=limit
    )


@router.get("/files/{file_id}/download")
async def admin_download_file(
    file_id: str,
    request: Request,
    user: WebAppUser = Depends(admin_user),
):
    from bot.manager_files_api import resolve_file_entry, serve_catalog_file

    app, item = resolve_file_entry(file_id)
    from bot.audit import record_file_access

    record_file_access(
        storage.store,
        actor_id=user.telegram_id,
        actor_role="administrator",
        file_id=file_id,
        application_id=getattr(app, "id", ""),
        action="download",
        source="admin_panel",
    )
    storage.store.save()
    inline = request.query_params.get("inline") == "1"
    return await serve_catalog_file(app, item, request, inline=inline)


@router.get("/files/{file_id}/preview")
async def admin_preview_file(file_id: str, user: WebAppUser = Depends(admin_user)):
    from bot.file_preview import PreviewUnsupported, build_preview
    from bot.manager_files_api import resolve_file_entry

    app, item = resolve_file_entry(file_id)
    from bot.audit import record_file_access

    record_file_access(
        storage.store,
        actor_id=user.telegram_id,
        actor_role="administrator",
        file_id=file_id,
        application_id=getattr(app, "id", ""),
        action="preview",
        source="admin_panel",
    )
    storage.store.save()
    ufs_version = item.get("ufs_version_id")
    from bot.file_service_client import FileServiceError, build_preview_from_ufs, ufs_enabled

    if ufs_enabled():
        if not ufs_version:
            raise HTTPException(409, "Предпросмотр недоступен без версии UFS")
        try:
            return await asyncio.to_thread(
                build_preview_from_ufs, ufs_version, item["name"], app.id, file_id
            )
        except FileServiceError as exc:
            raise HTTPException(exc.status, str(exc)) from exc
    from bot.bot_client import with_bot as _with_bot
    from bot.webapp_files import download_telegram_file

    async def load(bot):
        return await download_telegram_file(bot, item["file_id"])

    raw, mime, _ = await _with_bot(load)
    try:
        return build_preview(raw, item["name"], mime)
    except PreviewUnsupported as exc:
        raise HTTPException(400, str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "Не удалось открыть документ. Скачайте оригинал") from exc

def _admin_ufs_file(file_id: str):
    from bot.file_service_client import ufs_enabled
    from bot.manager_files_api import resolve_file_entry

    if not ufs_enabled():
        raise HTTPException(503, "UFS недоступен")
    app, item = resolve_file_entry(file_id)
    version_id = item.get("ufs_version_id")
    if not version_id:
        raise HTTPException(409, "Файл не привязан к UFS")
    return app, str(version_id)


@router.get("/files/{file_id}/sheets")
async def admin_file_sheets(file_id: str, user: WebAppUser = Depends(admin_user)):
    from bot.file_service_client import FileServiceError, list_version_sheets

    app, version_id = _admin_ufs_file(file_id)
    try:
        return await asyncio.to_thread(list_version_sheets, version_id, app.id)
    except FileServiceError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.get("/files/{file_id}/sheets/{sheet_id}/cells")
async def admin_file_sheet_cells(
    file_id: str, sheet_id: str, row: int = 0, rows: int = 100,
    col: int = 0, cols: int = 30, user: WebAppUser = Depends(admin_user),
):
    from bot.file_service_client import FileServiceError, fetch_sheet_cells

    app, version_id = _admin_ufs_file(file_id)
    try:
        return await asyncio.to_thread(
            fetch_sheet_cells, version_id, app.id, sheet_id,
            row=row, rows=rows, col=col, cols=cols,
        )
    except FileServiceError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.get("/files/{file_id}/ufs/versions")
async def admin_ufs_versions(
    file_id: str, cursor: int = 0, limit: int = 50,
    user: WebAppUser = Depends(admin_user),
):
    from bot.file_service_client import FileServiceError, list_versions_by_version

    app, version_id = _admin_ufs_file(file_id)
    try:
        data = await asyncio.to_thread(
            list_versions_by_version, version_id, app.id, cursor=cursor, limit=limit,
        )
        return {**data, "catalog_file_id": file_id, "current_version_id": version_id}
    except FileServiceError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.post("/files/{file_id}/ufs/diff")
async def admin_ufs_start_diff(
    file_id: str, body: dict, user: WebAppUser = Depends(admin_user),
):
    from bot.file_service_client import FileServiceError, list_versions_by_version, start_diff

    app, current = _admin_ufs_file(file_id)
    version_a = str(body.get("version_a") or "")
    version_b = str(body.get("version_b") or current)
    kind = str(body.get("kind") or "text")
    if kind not in {"text", "spreadsheet"} or not version_a:
        raise HTTPException(422, "Выберите версии файла")
    try:
        versions = await asyncio.to_thread(list_versions_by_version, current, app.id, cursor=0, limit=100)
        allowed = {str(item.get("version_id")) for item in versions.get("items", [])}
        if version_a not in allowed or version_b not in allowed:
            raise HTTPException(403, "Версия файла недоступна")
        job = await asyncio.to_thread(start_diff, app.id, version_a, version_b, kind=kind)
        app.manager_panel.setdefault("admin_diff_jobs", {})[str(job["job_id"])] = version_b
        storage.store.save()
        return job
    except FileServiceError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.get("/files/{file_id}/ufs/diff/jobs/{job_id}")
async def admin_ufs_poll_diff(
    file_id: str, job_id: str, version_b: str = "", user: WebAppUser = Depends(admin_user),
):
    from bot.file_service_client import FileServiceError, diff_metadata, fetch_job, list_versions_by_version

    app, current = _admin_ufs_file(file_id)
    try:
        versions = await asyncio.to_thread(list_versions_by_version, current, app.id, cursor=0, limit=100)
        allowed = {str(item.get("version_id")) for item in versions.get("items", [])}
        if (version_b or current) not in allowed:
            raise HTTPException(403, "Версия файла недоступна")
        if app.manager_panel.get("admin_diff_jobs", {}).get(job_id) != (version_b or current):
            raise HTTPException(403, "Задание недоступно")
        job = await asyncio.to_thread(fetch_job, job_id)
        if job.get("state") == "completed":
            meta = await asyncio.to_thread(diff_metadata, version_b or current, app.id)
            return {**job, "diff": meta or {}}
        return job
    except FileServiceError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
