"""Administrator file routes (downloads, previews and UFS version tooling)."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request

from bot import storage
from bot.admin_api_deps import admin_user
from bot.webapp_auth import WebAppUser

router = APIRouter(prefix="/api/admin")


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

