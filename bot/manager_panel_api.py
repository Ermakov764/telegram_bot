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
from bot.http_range import RangeHeaderError, parse_byte_range
from bot.manager_panel_commands import store_quote_draft
from bot.config import settings
from bot.app_locks import application_lock
from bot.storage import store, utc_now_iso
from datetime import datetime, timezone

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


def resolve_file_entry(file_id: str):
    app_id, separator, _ = file_id.partition("_")
    app = application(app_id)
    item = panel.file_catalog(store, app).get(file_id)
    if not separator or not item:
        raise HTTPException(404, "Файл не найден")
    return app, item


def resolve_file(file_id, user):
    app, item = resolve_file_entry(file_id)
    panel.accessible(store, app, user.telegram_id)
    return app, item


async def serve_catalog_file(
    app,
    item: dict,
    request: Request,
    *,
    inline: bool = False,
) -> Response:
    ufs_version = item.get("ufs_version_id")
    from bot.file_service_client import FileServiceError, fetch_derivative_bytes, fetch_original, ufs_enabled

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
        return _file_range_response(raw, mime, item["name"], request, inline=inline)
    if ufs_enabled() and not ufs_version:
        raise HTTPException(409, "Файл доступен только через UFS, версия не привязана")
    from bot.webapp_api import _with_bot
    from bot.webapp_files import download_telegram_file

    async def load(bot):
        return await download_telegram_file(bot, item["file_id"])

    raw, mime, _ = await _with_bot(load)
    return _file_range_response(raw, mime, item["name"], request, inline=inline)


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
    try:
        byte_range = parse_byte_range(range_header, size)
    except RangeHeaderError as exc:
        raise HTTPException(
            416,
            "Некорректный Range",
            headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes"},
        ) from exc
    if byte_range is None:
        raise HTTPException(
            416,
            "Range not satisfiable",
            headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes"},
        )
    headers["Content-Range"] = f"bytes {byte_range.start}-{byte_range.end}/{size}"
    headers["Content-Length"] = str(byte_range.length)
    return Response(
        raw[byte_range.start : byte_range.end + 1],
        status_code=206,
        media_type=mime,
        headers=headers,
    )


@router.get("/files/{file_id}/download")
async def download_file(
    file_id: str,
    request: Request,
    user: WebAppUser = Depends(manager_user),
):
    app, item = resolve_file(file_id, user)
    inline = request.query_params.get("inline") == "1"
    return await serve_catalog_file(app, item, request, inline=inline)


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

class UfsCompletenessIn(BaseModel):
    items: list[dict] = Field(default_factory=list)
    requirements: list[dict] = Field(default_factory=list)


class UfsDiffIn(BaseModel):
    version_a: str = Field(min_length=1)
    version_b: str | None = None
    kind: str = "text"


class UfsManifestCreateIn(BaseModel):
    business_ref: str = ""
    entries: list[dict] = Field(min_length=1, max_length=100)


def _ufs_file_triplet(file_id: str, user: WebAppUser):
    from bot.file_service_client import ufs_enabled

    if not ufs_enabled():
        raise HTTPException(503, "UFS недоступен")
    app, item = resolve_file(file_id, user)
    version_id = item.get("ufs_version_id")
    if not version_id:
        raise HTTPException(409, "Файл не привязан к UFS")
    return app, item, str(version_id)


@router.get("/files/{file_id}/sheets")
async def ufs_file_sheets(file_id: str, user: WebAppUser = Depends(manager_user)):
    import asyncio
    from bot.file_service_client import FileServiceError, list_version_sheets

    app, _, version_id = _ufs_file_triplet(file_id, user)
    try:
        return await asyncio.to_thread(list_version_sheets, version_id, app.id)
    except FileServiceError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.get("/files/{file_id}/sheets/{sheet_id}/cells")
async def ufs_file_sheet_cells(
    file_id: str,
    sheet_id: str,
    row: int = 0,
    rows: int = 100,
    col: int = 0,
    cols: int = 30,
    user: WebAppUser = Depends(manager_user),
):
    import asyncio
    from bot.file_service_client import FileServiceError, fetch_sheet_cells

    app, _, version_id = _ufs_file_triplet(file_id, user)
    try:
        return await asyncio.to_thread(
            fetch_sheet_cells, version_id, app.id, sheet_id, row=row, rows=rows, col=col, cols=cols
        )
    except FileServiceError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.get("/requests/{app_id}/ufs/search")
async def ufs_scope_search(
    app_id: str,
    query: str,
    mode: str = "metadata",
    cursor: int = 0,
    limit: int = 50,
    user: WebAppUser = Depends(manager_user),
):
    import asyncio
    from bot.file_service_client import FileServiceError, ufs_enabled, ufs_search

    if not ufs_enabled():
        raise HTTPException(503, "UFS недоступен")
    app = application(app_id)
    panel.accessible(store, app, user.telegram_id)
    try:
        return await asyncio.to_thread(ufs_search, app.id, query, mode=mode, cursor=cursor, limit=limit)
    except FileServiceError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.post("/requests/{app_id}/ufs/completeness")
async def ufs_scope_completeness(
    app_id: str, body: UfsCompletenessIn, user: WebAppUser = Depends(manager_user)
):
    import asyncio
    from bot.file_service_client import FileServiceError, ufs_completeness_check, ufs_enabled

    if not ufs_enabled():
        raise HTTPException(503, "UFS недоступен")
    app = application(app_id)
    panel.accessible(store, app, user.telegram_id)
    try:
        return await asyncio.to_thread(ufs_completeness_check, body.items, body.requirements)
    except FileServiceError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.get("/files/{file_id}/ufs/versions")
async def ufs_file_versions(
    file_id: str, cursor: int = 0, limit: int = 50, user: WebAppUser = Depends(manager_user)
):
    import asyncio
    from bot.file_service_client import FileServiceError, list_versions_by_version

    app, item, version_id = _ufs_file_triplet(file_id, user)
    try:
        data = await asyncio.to_thread(list_versions_by_version, version_id, app.id, cursor=cursor, limit=limit)
        return {**data, "catalog_file_id": file_id, "current_version_id": version_id, "name": item.get("name")}
    except FileServiceError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.post("/files/{file_id}/ufs/diff")
async def ufs_start_diff(file_id: str, body: UfsDiffIn, user: WebAppUser = Depends(manager_user)):
    import asyncio
    from bot.file_service_client import FileServiceError, list_versions_by_version, start_diff

    app, _, version_b = _ufs_file_triplet(file_id, user)
    version_a = body.version_a
    if body.version_b:
        version_b = body.version_b
    try:
        return await asyncio.to_thread(start_diff, app.id, version_a, version_b, kind=body.kind)
    except FileServiceError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.get("/files/{file_id}/ufs/diff/jobs/{job_id}")
async def ufs_poll_diff(
    file_id: str, job_id: str, version_b: str = "", user: WebAppUser = Depends(manager_user)
):
    import asyncio
    from bot.file_service_client import FileServiceError, diff_metadata, fetch_job

    app, _, default_b = _ufs_file_triplet(file_id, user)
    target_b = version_b or default_b
    try:
        job = await asyncio.to_thread(fetch_job, job_id)
        if job.get("state") == "completed":
            meta = await asyncio.to_thread(diff_metadata, target_b, app.id)
            return {**job, "diff": meta or {}}
        return job
    except FileServiceError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.post("/requests/{app_id}/ufs/manifests")
async def ufs_create_manifest(
    app_id: str, body: UfsManifestCreateIn, user: WebAppUser = Depends(manager_user)
):
    import asyncio
    from bot.file_service_client import FileServiceError, create_manifest, ufs_enabled

    if not ufs_enabled():
        raise HTTPException(503, "UFS недоступен")
    app = application(app_id)
    panel.accessible(store, app, user.telegram_id)
    catalog = panel.file_catalog(store, app)
    items = []
    for entry in body.entries:
        cid = entry.get("catalog_file_id") or entry.get("file_id")
        if not cid or cid not in catalog:
            raise HTTPException(404, "Файл манифеста недоступен")
        item = catalog[cid]
        version_id = item.get("ufs_version_id")
        if not version_id:
            raise HTTPException(409, f"UFS версия отсутствует: {item.get('name')}")
        items.append(
            {
                "version_id": str(version_id),
                "display_name": entry.get("display_name") or item.get("name"),
                "ordinal": len(items) + 1,
            }
        )
    ref = body.business_ref or f"crm:{app.id}"
    try:
        return await asyncio.to_thread(create_manifest, app.id, ref, items)
    except FileServiceError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.get("/requests/{app_id}/ufs/manifests/{manifest_id}")
async def ufs_read_manifest(
    app_id: str, manifest_id: str, user: WebAppUser = Depends(manager_user)
):
    import asyncio
    from bot.file_service_client import FileServiceError, get_manifest, ufs_enabled

    if not ufs_enabled():
        raise HTTPException(503, "UFS недоступен")
    app = application(app_id)
    panel.accessible(store, app, user.telegram_id)
    try:
        return await asyncio.to_thread(get_manifest, manifest_id)
    except FileServiceError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.post("/requests/{app_id}/ufs/manifests/{manifest_id}/zip")
async def ufs_manifest_zip_job(
    app_id: str, manifest_id: str, user: WebAppUser = Depends(manager_user)
):
    import asyncio
    from bot.file_service_client import FileServiceError, enqueue_manifest_zip, ufs_enabled

    if not ufs_enabled():
        raise HTTPException(503, "UFS недоступен")
    app = application(app_id)
    panel.accessible(store, app, user.telegram_id)
    try:
        return await asyncio.to_thread(enqueue_manifest_zip, manifest_id, app.id)
    except FileServiceError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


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
