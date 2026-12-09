"""Authenticated adapter between the manager design and existing bot operations."""
from __future__ import annotations

import asyncio
import hashlib
from io import BytesIO
from pathlib import PurePath
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from bot import manager_panel as panel
from bot import manager_panel_list
from bot.file_preview import PreviewUnsupported, build_preview, preview_capabilities
from bot.manager_panel_commands import store_quote_draft
from bot.config import settings
from bot.app_locks import application_lock
from bot.storage import store, utc_now_iso
from bot.upload_quota import release_upload_bytes, reserve_upload_bytes
from bot.webapp_auth import WebAppUser

router = APIRouter(prefix="/api/manager")


def _touch_panel_feed() -> None:
    panel.bump_panel_sequence()


async def manager_user(request: Request):
    from bot.webapp_api import get_webapp_user
    return await get_webapp_user(request)


def application(app_id):
    app = store.applications.get(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    return app


class CommandIn(BaseModel):
    command: str = Field(min_length=1, max_length=80)
    payload: dict = Field(default_factory=dict)


def check_version(request, app):
    if request.headers.get("if-match") != str(panel.revision(store, app)):
        raise HTTPException(409, "Запись изменилась. Обновите карточку перед повтором")


@router.get("/bootstrap")
async def get_bootstrap(lite: bool = True, user: WebAppUser = Depends(manager_user)):
    return panel.bootstrap(store, user.telegram_id, lite=lite)


@router.get("/requests/{app_id}")
async def get_request_detail(app_id: str, user: WebAppUser = Depends(manager_user)):
    return panel.request_detail(store, app_id, user.telegram_id)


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
    async with application_lock(app.id):
        panel.accessible(store, app, user.telegram_id, claim=body.command == "request.claim")
        commands = app.manager_panel.setdefault("commands", {})
        prior = commands.get(key)
        if prior:
            if prior["manager_id"] != user.telegram_id or prior["fingerprint"] != fingerprint:
                raise HTTPException(409, "Идентификатор уже использован для другого действия")
            if prior["status"] == "failed":
                commands.pop(key, None)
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
        store.save()
        try:
            await handler(store, app, user, body.payload)
        except HTTPException:
            commands.pop(key, None)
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
            store.save()
            raise HTTPException(502, "Операция не завершена. Повторите с новым идентификатором или обновите карточку") from exc
        commands[key]["status"] = "completed"
        panel.audit(app, user.telegram_id, body.command)
        store.save()
        _touch_panel_feed()
    return panel.bootstrap(store, user.telegram_id, hydrate_app_id=app.id)


@router.post("/requests/{app_id}/files")
async def upload_files(
    app_id: str,
    request: Request,
    files: list[UploadFile] = File(...),
    category: str = Form("material"),
    comment: str = Form(""),
    payout_id: str = Form(""),
    user: WebAppUser = Depends(manager_user),
):
    app = application(app_id)
    panel.accessible(store, app, user.telegram_id)
    if category not in {"material", "delivery", "payout", "refund"}:
        raise HTTPException(422, "Неизвестная категория файла")
    if not 1 <= len(files) <= 10:
        raise HTTPException(422, "Добавьте от 1 до 10 файлов")
    if len(comment) > 2000:
        raise HTTPException(422, "Комментарий слишком длинный")
    limit = min(settings.customer_max_file_mb, 20) * 1024 * 1024
    buffers = []
    for file in files:
        raw = await file.read(limit + 1)
        if not raw or len(raw) > limit:
            raise HTTPException(413, "Файл пуст или превышает допустимый размер")
        name = PurePath((file.filename or "file").replace("\\", "/")).name[:200]
        from bot.upload_safety import assert_upload_allowed

        assert_upload_allowed(name, mime=file.content_type or "", raw=raw)
        buffers.append((raw, name))
    key = request.headers.get("idempotency-key", "")
    if not key or len(key) > 100:
        raise HTTPException(422, "Не указан идентификатор загрузки")
    digest = hashlib.sha256((category + "\0" + comment).encode())
    for raw, name in buffers:
        digest.update(name.encode())
        digest.update(hashlib.sha256(raw).digest())
    total_bytes = sum(len(raw) for raw, _ in buffers)
    async with application_lock(app.id):
        panel.accessible(store, app, user.telegram_id)
        uploads = app.manager_panel.setdefault("uploads", {})
        upload_state = uploads.get(key)
        if upload_state:
            if upload_state["fingerprint"] != digest.hexdigest() or upload_state["manager_id"] != user.telegram_id:
                raise HTTPException(409, "Идентификатор загрузки уже использован")
        else:
            check_version(request, app)
            reserve_upload_bytes(app.manager_panel, total_bytes)
            upload_state = {"fingerprint": digest.hexdigest(), "manager_id": user.telegram_id, "ids": []}
            uploads[key] = upload_state
            store.save()
        from bot.webapp_api import _with_bot
        from bot.payment_receipt_upload import store_receipt_in_telegram
        from bot.manager_chat import resolve_content_mime
        from bot.file_service_client import ufs_enabled
        from bot.ufs_upload import mirror_to_ufs_or_fail
        uploaded = upload_state["ids"]

        async def upload(bot):
            for raw, name in buffers[len(uploaded):]:
                item = {
                    "id": f"{app.id}_{uuid4().hex[:20]}",
                    "name": name,
                    "size": len(raw),
                    "mime": resolve_content_mime(raw, "", name),
                    "category": category,
                    "hash": hashlib.sha256(raw).hexdigest(),
                    "at": utc_now_iso(),
                    "source": "Менеджер",
                    "comment": comment,
                    "stage": app.current_stage,
                }
                if category == "payout" and payout_id:
                    item["payout_id"] = payout_id
                if category == "delivery":
                    item["stage"] = app.current_stage
                ufs_key = f"{key}:{name}:{item['hash']}"
                if ufs_enabled():
                    version_id = await mirror_to_ufs_or_fail(
                        scope_id=app.id,
                        actor_id=user.telegram_id,
                        name=name,
                        raw=raw,
                        idempotency_key=ufs_key,
                        source="crm",
                    )
                    item["ufs_version_id"] = version_id
                    item["file_id"] = f"ufs:{version_id}"
                    item["kind"] = "document"
                else:
                    telegram_id, kind = await store_receipt_in_telegram(
                        bot, user.telegram_id, raw, name, as_photo=False
                    )
                    item["file_id"] = telegram_id
                    item["kind"] = kind
                app.manager_panel.setdefault("files", []).append(item)
                uploaded.append(item["id"])
                store.save()

        if ufs_enabled():
            await upload(None)
        else:
            await _with_bot(upload)
        panel.audit(app, user.telegram_id, f"Загружено файлов: {len(uploaded)}")
        store.save()
        _touch_panel_feed()
    result = panel.bootstrap(store, user.telegram_id, hydrate_app_id=app.id)
    result["uploadedIds"] = uploaded
    return result


def resolve_file(file_id, user):
    app_id, separator, _ = file_id.partition("_")
    app = application(app_id)
    panel.accessible(store, app, user.telegram_id)
    item = panel.file_catalog(store, app).get(file_id)
    if not separator or not item:
        raise HTTPException(404, "Файл не найден")
    return app, item


def _file_range_response(
    raw: bytes,
    mime: str,
    name: str,
    request: Request,
    *,
    inline: bool = False,
) -> Response:
    from bot.webapp_api import _content_disposition_filename

    size = len(raw)
    headers = {
        "Content-Disposition": _content_disposition_filename(name, inline=inline),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
        "Accept-Ranges": "bytes",
    }
    range_header = (request.headers.get("range") or "").strip()
    if not range_header:
        return Response(raw, media_type=mime, headers=headers)
    if not range_header.lower().startswith("bytes="):
        raise HTTPException(416, "Некорректный Range")
    span = range_header.split("=", 1)[1].strip()
    start_s, _, end_s = span.partition("-")
    try:
        start = int(start_s) if start_s else 0
        end = int(end_s) if end_s else size - 1
    except ValueError as exc:
        raise HTTPException(416, "Некорректный Range") from exc
    if start < 0 or end < start or start >= size:
        raise HTTPException(
            416,
            "Range not satisfiable",
            headers={"Content-Range": f"bytes */{size}"},
        )
    end = min(end, size - 1)
    chunk = raw[start : end + 1]
    headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    return Response(chunk, status_code=206, media_type=mime, headers=headers)


@router.get("/files/{file_id}/download")
async def download_file(
    file_id: str,
    request: Request,
    user: WebAppUser = Depends(manager_user),
):
    app, item = resolve_file(file_id, user)
    ufs_version = item.get("ufs_version_id")
    from bot.file_service_client import FileServiceError, fetch_derivative_bytes, fetch_original, ufs_enabled
    import asyncio

    if ufs_enabled() and ufs_version:
        derivative = (request.query_params.get("derivative") or "").strip()
        try:
            if derivative:
                raw, mime = await asyncio.to_thread(
                    fetch_derivative_bytes, ufs_version, app.id, derivative
                )
            else:
                raw, mime = await asyncio.to_thread(fetch_original, ufs_version, app.id)
        except FileServiceError as exc:
            raise HTTPException(exc.status, str(exc)) from exc
        inline = request.query_params.get("inline") == "1"
        return _file_range_response(raw, mime, item["name"], request, inline=inline)
    if ufs_enabled() and not ufs_version:
        raise HTTPException(409, "Файл доступен только через UFS, версия не привязана")
    from bot.webapp_api import _with_bot
    from bot.webapp_files import download_telegram_file

    async def load(bot):
        return await download_telegram_file(bot, item["file_id"])

    raw, mime, _ = await _with_bot(load)
    inline = request.query_params.get("inline") == "1"
    return _file_range_response(raw, mime, item["name"], request, inline=inline)


@router.get("/files/preview-capabilities")
async def get_preview_capabilities(user: WebAppUser = Depends(manager_user)):
    caps = preview_capabilities()
    from bot.file_service_client import ufs_enabled

    if ufs_enabled():
        caps["ufs"] = True
    return caps


@router.get("/files-service/health")
async def ufs_health_proxy(user: WebAppUser = Depends(manager_user)):
    from bot.file_service_client import ufs_enabled
    import asyncio
    import httpx

    from bot.config import settings as bot_settings

    if not ufs_enabled():
        return {"enabled": False}
    base = bot_settings.ufs_base_url.rstrip("/")

    async def fetch():
        with httpx.Client(timeout=10.0) as client:
            return client.get(
                f"{base}/internal/v1/admin/health",
                headers={"X-File-Service-Token": bot_settings.ufs_internal_auth_key},
            ).json()

    return {"enabled": True, "metrics": await asyncio.to_thread(fetch)}


@router.get("/files/{file_id}/preview")
async def preview_manager_file(file_id: str, user: WebAppUser = Depends(manager_user)):
    app, item = resolve_file(file_id, user)
    ufs_version = item.get("ufs_version_id")
    from bot.file_service_client import FileServiceError, build_preview_from_ufs, ufs_enabled
    import asyncio

    if ufs_enabled():
        if not ufs_version:
            raise HTTPException(409, "Предпросмотр недоступен без версии UFS")
        try:
            return await asyncio.to_thread(
                build_preview_from_ufs, ufs_version, item["name"], app.id, file_id
            )
        except FileServiceError as exc:
            raise HTTPException(exc.status, str(exc)) from exc
    from bot.webapp_api import _with_bot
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

class ArchiveIn(BaseModel):
    file_ids: list[str] = Field(min_length=1, max_length=100)


@router.post("/requests/{app_id}/archive")
async def download_archive(app_id: str, body: ArchiveIn, user: WebAppUser = Depends(manager_user)):
    app = application(app_id)
    panel.accessible(store, app, user.telegram_id)
    catalog = panel.file_catalog(store, app)
    if any(file_id not in catalog for file_id in body.file_ids):
        raise HTTPException(404, "Один из файлов недоступен")
    estimated = sum(int(catalog[file_id].get("size") or 0) for file_id in dict.fromkeys(body.file_ids))
    if estimated > 200 * 1024 * 1024:
        raise HTTPException(413, "Архив превышает 200 МБ")
    from bot.webapp_api import _with_bot
    from bot.webapp_files import download_telegram_file
    output = BytesIO()

    async def build(bot):
        total = 0
        used = set()
        with ZipFile(output, "w", ZIP_DEFLATED) as archive:
            for file_id in dict.fromkeys(body.file_ids):
                panel.accessible(store, app, user.telegram_id)
                item = catalog[file_id]
                raw, _, _ = await download_telegram_file(bot, item["file_id"])
                total += len(raw)
                if total > 200 * 1024 * 1024:
                    raise HTTPException(413, "Архив превышает 200 МБ")
                filename = PurePath(item["name"].replace("\\", "/")).name or "file"
                original = PurePath(filename)
                suffix = 2
                while filename in used:
                    filename = f"{original.stem} ({suffix}){original.suffix}"
                    suffix += 1
                used.add(filename)
                archive.writestr(filename, raw)
    await _with_bot(build)
    return Response(output.getvalue(), media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="materials-{app.id[:8]}.zip"', "X-Content-Type-Options": "nosniff",
    })
