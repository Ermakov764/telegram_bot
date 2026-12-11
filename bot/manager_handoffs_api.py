"""Manager and administrator handoff endpoints."""

from __future__ import annotations

from contextlib import AsyncExitStack

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from bot import manager_handoffs as service
from bot import storage
from bot.admin_panel_api import admin_user
from bot.app_locks import application_lock
from bot.manager_panel_api import manager_user
from bot.webapp_auth import WebAppUser

router = APIRouter(prefix="/api")


def _error(exc: service.HandoffError) -> HTTPException:
    status = {
        "FORBIDDEN": 403,
        "NOT_FOUND": 404,
        "MANAGER_UNAVAILABLE": 409,
        "CONFLICT": 409,
        "STALE_VERSION": 409,
        "BAD_STATE": 409,
        "SAME_MANAGER": 422,
    }.get(exc.code, 422)
    return HTTPException(status, exc.message)


class HandoffCreateIn(BaseModel):
    to_manager_id: int = Field(gt=0, lt=2**63)
    object_ids: list[str] = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=1, max_length=1000)


class HandoffAdminCreateIn(HandoffCreateIn):
    from_manager_id: int = Field(gt=0, lt=2**63)


class HandoffPreviewIn(BaseModel):
    object_ids: list[str] = Field(min_length=1, max_length=100)
    from_manager_id: int | None = Field(default=None, gt=0, lt=2**63)


class HandoffAcceptIn(BaseModel):
    expected_version: int | None = Field(default=None, ge=1)


class HandoffCancelIn(BaseModel):
    reason: str = Field(default="", max_length=1000)


async def _lock_objects(object_ids: list[str]):
    stack = AsyncExitStack()
    for object_id in sorted(set(object_ids)):
        await stack.enter_async_context(application_lock(object_id))
    return stack


@router.get("/manager/handoffs")
async def manager_handoffs(user: WebAppUser = Depends(manager_user)):
    rows = service.list_handoffs(storage.store, manager_id=user.telegram_id)
    return {
        "handoffs": rows,
        "incoming": [
            row
            for row in rows
            if row["state"] == "pending" and row["to_manager_id"] == str(user.telegram_id)
        ],
        "outgoing": [
            row
            for row in rows
            if row["state"] == "pending" and row["from_manager_id"] == str(user.telegram_id)
        ],
    }


@router.post("/manager/handoffs/preview")
async def manager_handoff_preview(
    body: HandoffPreviewIn, user: WebAppUser = Depends(manager_user)
):
    try:
        return service.preview(
            storage.store,
            from_id=user.telegram_id,
            object_ids=body.object_ids,
        )
    except service.HandoffError as exc:
        raise _error(exc) from exc


@router.post("/manager/handoffs")
async def manager_handoff_create(
    body: HandoffCreateIn, user: WebAppUser = Depends(manager_user)
):
    stack = await _lock_objects(body.object_ids)
    async with stack:
        try:
            return service.create(
                storage.store,
                actor_id=user.telegram_id,
                from_id=user.telegram_id,
                to_id=body.to_manager_id,
                object_ids=body.object_ids,
                reason=body.reason,
            )
        except service.HandoffError as exc:
            raise _error(exc) from exc


@router.post("/manager/handoffs/{handoff_id}/accept")
async def manager_handoff_accept(
    handoff_id: str,
    body: HandoffAcceptIn,
    user: WebAppUser = Depends(manager_user),
):
    try:
        existing = service.get_handoff(storage.store, handoff_id)
    except service.HandoffError as exc:
        raise _error(exc) from exc
    ids = [item["id"] for item in existing.get("items") or []]
    stack = await _lock_objects(ids)
    async with stack:
        try:
            return service.accept(
                storage.store,
                handoff_id=handoff_id,
                actor_id=user.telegram_id,
                expected_version=body.expected_version,
            )
        except service.HandoffError as exc:
            raise _error(exc) from exc


@router.post("/manager/handoffs/{handoff_id}/cancel")
async def manager_handoff_cancel(
    handoff_id: str,
    body: HandoffCancelIn,
    user: WebAppUser = Depends(manager_user),
):
    try:
        return service.cancel(
            storage.store,
            handoff_id=handoff_id,
            actor_id=user.telegram_id,
            reason=body.reason,
        )
    except service.HandoffError as exc:
        raise _error(exc) from exc


@router.get("/admin/handoffs")
async def admin_handoffs(user: WebAppUser = Depends(admin_user)):
    rows = service.list_handoffs(storage.store)
    return {"handoffs": rows, "pending": sum(1 for row in rows if row["state"] == "pending")}


@router.post("/admin/handoffs/preview")
async def admin_handoff_preview(
    body: HandoffPreviewIn, user: WebAppUser = Depends(admin_user)
):
    if not body.from_manager_id:
        raise HTTPException(422, "Выберите текущего ответственного")
    try:
        return service.preview(
            storage.store,
            from_id=body.from_manager_id,
            object_ids=body.object_ids,
        )
    except service.HandoffError as exc:
        raise _error(exc) from exc


@router.post("/admin/handoffs")
async def admin_handoff_create(
    body: HandoffAdminCreateIn, user: WebAppUser = Depends(admin_user)
):
    stack = await _lock_objects(body.object_ids)
    async with stack:
        try:
            return service.create(
                storage.store,
                actor_id=user.telegram_id,
                from_id=body.from_manager_id,
                to_id=body.to_manager_id,
                object_ids=body.object_ids,
                reason=body.reason,
                admin=True,
            )
        except service.HandoffError as exc:
            raise _error(exc) from exc


@router.post("/admin/handoffs/{handoff_id}/cancel")
async def admin_handoff_cancel(
    handoff_id: str,
    body: HandoffCancelIn,
    user: WebAppUser = Depends(admin_user),
):
    try:
        return service.cancel(
            storage.store,
            handoff_id=handoff_id,
            actor_id=user.telegram_id,
            reason=body.reason,
            admin=True,
        )
    except service.HandoffError as exc:
        raise _error(exc) from exc
