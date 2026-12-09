"""Gateway for UFS technical admin UI (file_admin role)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse

from bot.config import settings
from bot.manager_panel_api import manager_user
from bot.webapp_auth import WebAppUser  # same as manager_panel_api

router = APIRouter(prefix="/api/manager/files-admin")


def file_admin(user: WebAppUser = Depends(manager_user)) -> WebAppUser:
    if user.telegram_id not in settings.ufs_admin_ids() and user.telegram_id not in settings.manager_ids():
        raise HTTPException(403, "Недостаточно прав")
    return user


def _ufs_get(path: str) -> dict:
    base = settings.ufs_base_url.rstrip("/")
    with httpx.Client(timeout=30.0) as client:
        response = client.get(
            f"{base}/internal/v1{path}",
            headers={"X-File-Service-Token": settings.ufs_internal_auth_key},
        )
        if response.status_code >= 400:
            raise HTTPException(response.status_code, "Сервис файлов недоступен")
        return response.json()


@router.get("/page", response_class=HTMLResponse)
async def admin_page(user: WebAppUser = Depends(file_admin)):
    path = Path(__file__).resolve().parent.parent / "webapp" / "manager_v2" / "ufs_admin.html"
    return HTMLResponse(path.read_text(encoding="utf-8"), headers={"Cache-Control": "no-store"})


@router.get("/health")
async def admin_health(user: WebAppUser = Depends(file_admin)):
    from bot.file_service_client import ufs_enabled

    if not ufs_enabled():
        return {"enabled": False}
    return await asyncio.to_thread(_ufs_get, "/admin/health")


@router.get("/jobs")
async def admin_jobs(user: WebAppUser = Depends(file_admin)):
    return await asyncio.to_thread(_ufs_get, "/admin/jobs")


@router.get("/policies")
async def admin_policies(user: WebAppUser = Depends(file_admin)):
    return await asyncio.to_thread(_ufs_get, "/admin/policies")