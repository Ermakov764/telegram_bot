"""Owner approval of staff invitations."""

from __future__ import annotations

from datetime import datetime, timezone

from aiogram.utils.web_app import safe_parse_webapp_init_data
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from bot.config import settings
from bot.staff_access import (
    StaffAccessError, approve_invitation, change_staff_access, create_invitation,
    is_owner, list_access_audit, list_invitations, list_staff,
)
from bot import storage
from bot.webapp_auth import WebAppUser

router = APIRouter(prefix="/api/owner")


def _error(exc: StaffAccessError) -> HTTPException:
    status = {
        "FORBIDDEN": 403, "NOT_FOUND": 404, "UNAVAILABLE": 503,
        "ROLE_CONFLICT": 409, "NOT_CLAIMED": 409, "EXPIRED": 410,
        "ACTIVE_WORK": 409, "STALE_VERSION": 409, "BAD_STATE": 409,
    }.get(exc.code, 422)
    return HTTPException(status, exc.message)


async def owner_user(request: Request) -> WebAppUser:
    from bot.admin_panel_api import admin_user

    user = await admin_user(request)
    if storage.store.get_role(user.telegram_id) != "superuser":
        raise HTTPException(403, "Доступ только владельцу")
    try:
        owner = is_owner(user.telegram_id)
    except StaffAccessError as exc:
        raise HTTPException(503, exc.message)
    if not owner:
        raise HTTPException(403, "Доступ только владельцу")
    return user


def _fresh_owner_session(request: Request) -> None:
    if settings.webapp_dev_bypass and not settings.webapp_production:
        return
    from bot.webapp_auth import init_data_from_request as _init_data_from_request

    try:
        parsed = safe_parse_webapp_init_data(settings.bot_token, _init_data_from_request(request))
    except (ValueError, TypeError):
        raise HTTPException(401, "Проверка Telegram не пройдена")
    if not parsed.auth_date:
        raise HTTPException(401, "Откройте панель заново для подтверждения")
    age = (datetime.now(timezone.utc) - parsed.auth_date.astimezone(timezone.utc)).total_seconds()
    if age < -300 or age > 300:
        raise HTTPException(401, "Откройте панель заново для подтверждения")


class InvitationIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    role: str = Field(pattern="^(manager|administrator|executor)$")
    bound_id: int | None = Field(default=None, gt=0, lt=2**63)
    ttl_hours: int = Field(default=24)
    note: str = Field(default="", max_length=500)


class AccessChangeIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    expected_version: int = Field(ge=0)


@router.get("/invitations")
async def owner_invitations(user: WebAppUser = Depends(owner_user)):
    try:
        return {"invitations": list_invitations(actor_id=user.telegram_id)}
    except StaffAccessError as exc:
        raise _error(exc)


@router.post("/invitations")
async def owner_create_invitation(body: InvitationIn, user: WebAppUser = Depends(owner_user)):
    try:
        return create_invitation(
            actor_id=user.telegram_id, role=body.role, name=body.name,
            bound_id=body.bound_id, ttl_hours=body.ttl_hours, note=body.note,
        )
    except StaffAccessError as exc:
        raise _error(exc)


@router.post("/invitations/{invitation_id}/approve")
async def owner_approve_invitation(
    invitation_id: str, request: Request, user: WebAppUser = Depends(owner_user),
):
    _fresh_owner_session(request)
    try:
        return approve_invitation(actor_id=user.telegram_id, invitation_id=invitation_id)
    except StaffAccessError as exc:
        raise _error(exc)


@router.get("/staff")
async def owner_staff(user: WebAppUser = Depends(owner_user)):
    try:
        return {"staff": list_staff(actor_id=user.telegram_id)}
    except StaffAccessError as exc:
        raise _error(exc)


@router.get("/staff/audit")
async def owner_staff_audit(user: WebAppUser = Depends(owner_user)):
    try:
        return {"events": list_access_audit(actor_id=user.telegram_id)}
    except StaffAccessError as exc:
        raise _error(exc)


@router.post("/staff/{telegram_id}/{role}/{action}")
async def owner_change_staff(
    telegram_id: int, role: str, action: str, body: AccessChangeIn,
    request: Request, user: WebAppUser = Depends(owner_user),
):
    _fresh_owner_session(request)
    try:
        return change_staff_access(
            actor_id=user.telegram_id, telegram_id=telegram_id, role=role,
            action=action, reason=body.reason,
            expected_version=body.expected_version,
        )
    except StaffAccessError as exc:
        raise _error(exc)
