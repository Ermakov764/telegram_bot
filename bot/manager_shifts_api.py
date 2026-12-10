"""Shift calendar and attendance API for administrators and managers."""

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from bot.admin_panel_api import admin_user
from bot.manager_panel_api import manager_user
from bot.manager_shifts import ShiftError, change_shift, coverage_gaps, create_shift, edit_shift, list_shifts
from bot.webapp_auth import WebAppUser

router = APIRouter(prefix="/api")


def _error(exc: ShiftError) -> HTTPException:
    status = {
        "FORBIDDEN": 403, "NOT_FOUND": 404, "UNAVAILABLE": 503,
        "OVERLAP": 409, "STALE_VERSION": 409, "BAD_STATE": 409,
        "MISSED": 409, "NOT_STARTED": 409,
    }.get(exc.code, 422)
    return HTTPException(status, exc.message)


def _period(start: datetime, end: datetime) -> None:
    if start.tzinfo is None or end.tzinfo is None or end <= start or end - start > timedelta(days=31):
        raise HTTPException(422, "Укажите период до 31 дня с часовым поясом")


class ShiftIn(BaseModel):
    manager_id: int = Field(gt=0, lt=2**63)
    start_local: datetime
    end_local: datetime
    timezone: str = Field(default="Europe/Moscow", max_length=64)
    reason: str = Field(min_length=1, max_length=500)
    repeat_count: int = Field(default=1, ge=1, le=366)
    repeat_days: int = Field(default=1, ge=1, le=7)


class ShiftActionIn(BaseModel):
    expected_version: int = Field(ge=1)


class ShiftEditIn(BaseModel):
    start_local: datetime
    end_local: datetime
    timezone: str = Field(default="Europe/Moscow", max_length=64)
    reason: str = Field(min_length=1, max_length=500)
    expected_version: int = Field(ge=1)


@router.patch("/admin/shifts/{shift_id}")
async def admin_edit_shift(shift_id: str, body: ShiftEditIn, user: WebAppUser = Depends(admin_user)):
    try:
        return edit_shift(
            shift_id=shift_id, actor_id=user.telegram_id, expected_version=body.expected_version,
            start_local=body.start_local, end_local=body.end_local,
            zone=body.timezone, reason=body.reason,
        )
    except ShiftError as exc:
        raise _error(exc)


@router.get("/admin/shifts")
async def admin_shifts(start: datetime, end: datetime, user: WebAppUser = Depends(admin_user)):
    _period(start, end)
    try:
        shifts = list_shifts(start=start, end=end)
        return {"shifts": shifts, "coverage_gaps": coverage_gaps(shifts, start=start, end=end)}
    except ShiftError as exc:
        raise _error(exc)


@router.post("/admin/shifts")
async def admin_create_shift(body: ShiftIn, user: WebAppUser = Depends(admin_user)):
    try:
        return create_shift(
            actor_id=user.telegram_id, manager_id=body.manager_id,
            start_local=body.start_local, end_local=body.end_local,
            zone=body.timezone, reason=body.reason,
            repeat_count=body.repeat_count, repeat_days=body.repeat_days,
        )
    except ShiftError as exc:
        raise _error(exc)


@router.post("/admin/shifts/{shift_id}/{action}")
async def admin_change_shift(shift_id: str, action: str, body: ShiftActionIn,
                             user: WebAppUser = Depends(admin_user)):
    try:
        return change_shift(
            shift_id=shift_id, actor_id=user.telegram_id, action=action,
            expected_version=body.expected_version, admin=True,
        )
    except ShiftError as exc:
        raise _error(exc)


@router.get("/manager/shifts")
async def manager_shifts(start: datetime, end: datetime, user: WebAppUser = Depends(manager_user)):
    _period(start, end)
    try:
        return {"shifts": list_shifts(start=start, end=end, manager_id=user.telegram_id)}
    except ShiftError as exc:
        raise _error(exc)


@router.post("/manager/shifts/{shift_id}/{action}")
async def manager_change_shift(shift_id: str, action: str, body: ShiftActionIn,
                               user: WebAppUser = Depends(manager_user)):
    try:
        return change_shift(
            shift_id=shift_id, actor_id=user.telegram_id, action=action,
            expected_version=body.expected_version,
        )
    except ShiftError as exc:
        raise _error(exc)
