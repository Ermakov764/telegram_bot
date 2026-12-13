"""Authenticated adapter between the manager design and existing bot operations."""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from bot import manager_panel as panel
from bot import manager_panel_list
from bot.app_locks import application_lock
from bot.manager_api_deps import (
    application,
    check_version,
    manager_user,
    touch_panel_feed as _touch_panel_feed,
)
from bot.manager_panel_commands import store_quote_draft
from bot.storage import store, utc_now_iso
from bot.webapp_auth import WebAppUser

COMMAND_LEASE_SECONDS = 120


def _command_lease_expired(record: dict) -> bool:
    if record.get("status") != "processing":
        return False
    try:
        started = datetime.fromisoformat(str(record.get("at", "")).replace("Z", "+00:00"))
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return True
    age = (datetime.now(timezone.utc) - started.astimezone(timezone.utc)).total_seconds()
    return age >= COMMAND_LEASE_SECONDS


router = APIRouter(prefix="/api/manager")


class CommandIn(BaseModel):
    command: str = Field(min_length=1, max_length=80)
    payload: dict = Field(default_factory=dict)


@router.get("/bootstrap")
async def get_bootstrap(lite: bool = True, user: WebAppUser = Depends(manager_user)):
    return panel.bootstrap(store, user.telegram_id, lite=lite)


@router.get("/requests/{app_id}")
async def get_request_detail(app_id: str, user: WebAppUser = Depends(manager_user)):
    return panel.request_detail(store, app_id, user.telegram_id)


@router.get("/requests/{app_id}/conversation")
async def get_conversation(
    app_id: str,
    role: str = "customer",
    after: str = "",
    limit: int = 80,
    user: WebAppUser = Depends(manager_user),
):
    app = application(app_id)
    panel.accessible(store, app, user.telegram_id)
    return panel.conversation_bundle(store, app, user.telegram_id, role, after=after, limit=limit)


@router.get("/requests/{app_id}/commands/{command_key}")
async def get_command_status(app_id: str, command_key: str, user: WebAppUser = Depends(manager_user)):
    if not command_key or len(command_key) > 100:
        raise HTTPException(422, "Не указан идентификатор операции")
    app = application(app_id)
    panel.accessible(store, app, user.telegram_id)
    record = app.manager_panel.get("commands", {}).get(command_key)
    if not record:
        from bot import crm_db

        pg = crm_db.load_command_journal(command_key)
        if pg and pg.get("application_id") == app.id:
            record = {
                "manager_id": pg["manager_id"],
                "fingerprint": pg["fingerprint"],
                "status": pg["status"],
                "error": pg.get("error"),
            }
    if not record:
        raise HTTPException(404, "Операция не найдена")
    if record.get("manager_id") != user.telegram_id:
        raise HTTPException(403, "Операция принадлежит другому менеджеру")
    return {
        "status": record.get("status"),
        "error": record.get("error"),
        "completed": record.get("status") == "completed",
        "retryable": record.get("status") in ("failed", "rejected"),
    }


class QuoteDraftIn(BaseModel):
    values: dict = Field(default_factory=dict)


@router.put("/requests/{app_id}/quote-draft")
async def put_quote_draft(
    app_id: str,
    body: QuoteDraftIn,
    request: Request,
    user: WebAppUser = Depends(manager_user),
):
    app = application(app_id)
    panel.accessible(store, app, user.telegram_id)
    if request.headers.get("if-match"):
        check_version(request, app)
    draft = store_quote_draft(store, app, user, body.values)
    _touch_panel_feed()
    return {
        "quoteDraft": draft,
        "version": panel.revision(store, app),
    }


@router.get("/requests")
async def get_request_list(
    panel: str = "apps",
    ui_filter: str = "all",
    search: str = "",
    status: str = "all",
    statuses: str = "",
    sort: str = "priority",
    offset: int = 0,
    limit: int = 12,
    board: bool = True,
    quick: str = "",
    pinned: str = "",
    user: WebAppUser = Depends(manager_user),
):
    if panel not in {"tasks", "apps", "orders", "chats", "finance"}:
        raise HTTPException(422, "Неизвестный раздел")
    if sort not in {"priority", "deadline", "unread", "amount"}:
        raise HTTPException(422, "Неизвестная сортировка")
    return manager_panel_list.list_requests(
        store,
        user.telegram_id,
        panel_name=panel,
        ui_filter=ui_filter,
        search=search,
        status=status,
        statuses=statuses,
        sort=sort,
        offset=offset,
        limit=limit,
        board=board,
        quick=quick,
        pinned=pinned,
    )


@router.get("/events")
async def poll_manager_events(since: int = 0, epoch: str = "", user: WebAppUser = Depends(manager_user)):
    sequence = panel.panel_sequence
    refresh = sequence > since or (epoch and epoch != panel.panel_epoch)
    return {"sequence": sequence, "epoch": panel.panel_epoch, "refresh": refresh}


@router.post("/requests/{app_id}/commands")
async def post_command(app_id: str, body: CommandIn, request: Request, user: WebAppUser = Depends(manager_user)):
    app = application(app_id)
    panel.accessible(store, app, user.telegram_id, claim=body.command == "request.claim")
    key = request.headers.get("idempotency-key", "")
    if not key or len(key) > 100:
        raise HTTPException(422, "Не указан идентификатор операции")
    fingerprint = hashlib.sha256(body.model_dump_json().encode()).hexdigest()
    from bot import crm_db

    async with application_lock(app.id):
        panel.accessible(store, app, user.telegram_id, claim=body.command == "request.claim")
        commands = app.manager_panel.setdefault("commands", {})
        prior = commands.get(key)
        if not prior:
            pg_prior = crm_db.load_command_journal(key)
            if pg_prior and pg_prior.get("application_id") == app.id:
                prior = {
                    "manager_id": pg_prior["manager_id"],
                    "fingerprint": pg_prior["fingerprint"],
                    "status": pg_prior["status"],
                    "error": pg_prior.get("error"),
                }
        if prior:
            if prior["manager_id"] != user.telegram_id or prior["fingerprint"] != fingerprint:
                raise HTTPException(409, "Идентификатор уже использован для другого действия")
            if prior["status"] in ("failed", "rejected"):
                commands.pop(key, None)
            elif prior["status"] == "processing":
                if _command_lease_expired(prior):
                    commands.pop(key, None)
                else:
                    raise HTTPException(409, "Проверьте состояние предыдущей операции перед повтором")
            elif prior["status"] != "completed":
                raise HTTPException(409, "Проверьте состояние предыдущей операции перед повтором")
            else:
                return panel.bootstrap(store, user.telegram_id, hydrate_app_id=app.id)
        check_version(request, app)
        from bot.manager_panel_commands import COMMANDS
        from bot.manager_panel_work import COMMANDS as WORK_COMMANDS
        from bot.manager_stage_specs import update_spec
        handler = update_spec if body.command == "stage.update_spec" else COMMANDS.get(body.command) or WORK_COMMANDS.get(body.command)
        if not handler:
            raise HTTPException(422, "Неизвестное действие")
        commands[key] = {"manager_id": user.telegram_id, "fingerprint": fingerprint, "status": "processing", "at": utc_now_iso()}
        crm_db.upsert_command_journal(
            application_id=app.id,
            idempotency_key=key,
            manager_id=user.telegram_id,
            fingerprint=fingerprint,
            command=body.command,
            status="processing",
        )
        store.save()
        try:
            await handler(store, app, user, body.payload)
        except HTTPException as exc:
            commands[key] = {
                "manager_id": user.telegram_id,
                "fingerprint": fingerprint,
                "status": "rejected",
                "error": str(exc.detail)[:500],
                "at": utc_now_iso(),
            }
            crm_db.upsert_command_journal(
                application_id=app.id,
                idempotency_key=key,
                manager_id=user.telegram_id,
                fingerprint=fingerprint,
                command=body.command,
                status="rejected",
                error=str(exc.detail)[:500],
            )
            store.save()
            raise
        except Exception as exc:
            commands[key] = {
                "manager_id": user.telegram_id,
                "fingerprint": fingerprint,
                "status": "failed",
                "error": str(exc)[:500],
                "at": utc_now_iso(),
            }
            crm_db.upsert_command_journal(
                application_id=app.id,
                idempotency_key=key,
                manager_id=user.telegram_id,
                fingerprint=fingerprint,
                command=body.command,
                status="failed",
                error=str(exc)[:500],
            )
            store.save()
            raise HTTPException(502, "Операция не завершена. Повторите с новым идентификатором или обновите карточку") from exc
        commands[key]["status"] = "completed"
        crm_db.upsert_command_journal(
            application_id=app.id,
            idempotency_key=key,
            manager_id=user.telegram_id,
            fingerprint=fingerprint,
            command=body.command,
            status="completed",
        )
        panel.audit(app, user.telegram_id, body.command)
        store.save()
        _touch_panel_feed()
    return panel.bootstrap(store, user.telegram_id, hydrate_app_id=app.id)
