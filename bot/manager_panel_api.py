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
from bot.manager_panel_commands import store_quote_draft
from bot.config import settings
from bot.storage import store, utc_now_iso
from bot.webapp_auth import WebAppUser

router = APIRouter(prefix="/api/manager")
command_locks: dict[str, asyncio.Lock] = {}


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
async def get_bootstrap(user: WebAppUser = Depends(manager_user)):
    return panel.bootstrap(store, user.telegram_id)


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
        sort=sort,
        offset=offset,
        limit=limit,
        board=board,
    )


@router.get("/events")
async def poll_manager_events(since: int = 0, user: WebAppUser = Depends(manager_user)):
    sequence = panel.panel_sequence
    return {"sequence": sequence, "refresh": sequence > since}


@router.post("/requests/{app_id}/commands")
async def post_command(app_id: str, body: CommandIn, request: Request, user: WebAppUser = Depends(manager_user)):
    app = application(app_id)
    panel.accessible(store, app, user.telegram_id, claim=body.command == "request.claim")
    key = request.headers.get("idempotency-key", "")
    if not key or len(key) > 100:
        raise HTTPException(422, "Не указан идентификатор операции")
    fingerprint = hashlib.sha256(body.model_dump_json().encode()).hexdigest()
    async with command_locks.setdefault(app.id, asyncio.Lock()):
        panel.accessible(store, app, user.telegram_id, claim=body.command == "request.claim")
        commands = app.manager_panel.setdefault("commands", {})
        prior = commands.get(key)
        if prior:
            if prior["manager_id"] != user.telegram_id or prior["fingerprint"] != fingerprint:
                raise HTTPException(409, "Идентификатор уже использован для другого действия")
            if prior["status"] != "completed":
                raise HTTPException(409, "Проверьте состояние предыдущей операции перед повтором")
            return panel.bootstrap(store, user.telegram_id)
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
        commands[key]["status"] = "completed"
        panel.audit(app, user.telegram_id, body.command)
        store.save()
        _touch_panel_feed()
    return panel.bootstrap(store, user.telegram_id)


@router.post("/requests/{app_id}/files")
async def upload_files(
    app_id: str, request: Request, files: list[UploadFile] = File(...), category: str = Form("material"),
    comment: str = Form(""),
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
        buffers.append((raw, PurePath((file.filename or "file").replace("\\", "/")).name[:200]))
    key = request.headers.get("idempotency-key", "")
    if not key or len(key) > 100:
        raise HTTPException(422, "Не указан идентификатор загрузки")
    digest = hashlib.sha256((category + "\0" + comment).encode())
    for raw, name in buffers:
        digest.update(name.encode())
        digest.update(hashlib.sha256(raw).digest())
    async with command_locks.setdefault(app.id, asyncio.Lock()):
        panel.accessible(store, app, user.telegram_id)
        uploads = app.manager_panel.setdefault("uploads", {})
        upload_state = uploads.get(key)
        if upload_state:
            if upload_state["fingerprint"] != digest.hexdigest() or upload_state["manager_id"] != user.telegram_id:
                raise HTTPException(409, "Идентификатор загрузки уже использован")
        else:
            check_version(request, app)
            upload_state = {"fingerprint": digest.hexdigest(), "manager_id": user.telegram_id, "ids": []}
            uploads[key] = upload_state
            store.save()
        from bot.webapp_api import _with_bot
        from bot.payment_receipt_upload import store_receipt_in_telegram
        from bot.manager_chat import resolve_content_mime
        uploaded = upload_state["ids"]

        async def upload(bot):
            for raw, name in buffers[len(uploaded):]:
                telegram_id, kind = await store_receipt_in_telegram(bot, user.telegram_id, raw, name, as_photo=False)
                item = {"id": f"{app.id}_{uuid4().hex[:20]}", "file_id": telegram_id,
                        "name": name, "size": len(raw), "kind": kind,
                        "mime": resolve_content_mime(raw, "", name), "category": category,
                        "hash": hashlib.sha256(raw).hexdigest(), "at": utc_now_iso(), "source": "Менеджер", "comment": comment}
                app.manager_panel.setdefault("files", []).append(item)
                uploaded.append(item["id"])
                store.save()
        await _with_bot(upload)
        panel.audit(app, user.telegram_id, f"Загружено файлов: {len(uploaded)}")
        store.save()
        _touch_panel_feed()
    result = panel.bootstrap(store, user.telegram_id)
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


@router.get("/files/{file_id}/download")
async def download_file(file_id: str, user: WebAppUser = Depends(manager_user)):
    _, item = resolve_file(file_id, user)
    from bot.webapp_api import _with_bot, _content_disposition_filename
    from bot.webapp_files import download_telegram_file

    async def load(bot):
        return await download_telegram_file(bot, item["file_id"])
    raw, mime, _ = await _with_bot(load)
    return Response(raw, media_type=mime, headers={
        "Content-Disposition": _content_disposition_filename(item["name"], inline=False),
        "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
    })


@router.get("/files/{file_id}/preview")
async def preview_office_file(file_id: str, user: WebAppUser = Depends(manager_user)):
    _, item = resolve_file(file_id, user)
    suffix = PurePath(item["name"]).suffix.lower()
    if suffix not in {".docx", ".xlsx", ".pdf"}:
        raise HTTPException(400, "Просмотр этого формата недоступен")
    from bot.webapp_api import _with_bot
    from bot.webapp_files import download_telegram_file

    async def load(bot):
        return await download_telegram_file(bot, item["file_id"])

    raw, mime, _ = await _with_bot(load)
    try:
        if suffix == ".pdf":
            text = ""
            try:
                from pypdf import PdfReader

                reader = PdfReader(BytesIO(raw))
                if len(reader.pages) > 80:
                    raise HTTPException(413, "PDF слишком большой для просмотра")
                chunks = []
                for page in reader.pages[:80]:
                    chunks.append(page.extract_text() or "")
                text = "\n".join(chunks)
            except HTTPException:
                raise
            except Exception:
                raise HTTPException(422, "Не удалось извлечь текст PDF. Скачайте оригинал")
            if not text.strip():
                text = "Текст в документе не найден. Откройте файл в стороннем просмотрщике."
            return {"kind": "pdf", "text": text[:200_000], "mime": mime}
        with ZipFile(BytesIO(raw)) as archive:
            entries = archive.infolist()
            if len(entries) > 5000 or sum(entry.file_size for entry in entries) > 50 * 1024 * 1024:
                raise HTTPException(413, "Документ слишком велик для просмотра")
            if suffix == ".docx":
                from xml.etree import ElementTree
                document = archive.read("word/document.xml")
                root = ElementTree.fromstring(document)
                namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
                paragraphs = ["".join(node.text or "" for node in paragraph.iter(namespace + "t"))
                              for paragraph in root.iter(namespace + "p")]
                return {"kind": "docx", "text": "\n".join(paragraphs)[:200_000]}
        from bot.xlsx_preview import xlsx_preview_html
        html, sheet_name, sheet_count = xlsx_preview_html(raw)
        return {"kind": "xlsx", "html": html, "sheet_name": sheet_name, "sheet_count": sheet_count}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(422, "Не удалось открыть документ. Скачайте оригинал")


class ArchiveIn(BaseModel):
    file_ids: list[str] = Field(min_length=1, max_length=100)


@router.post("/requests/{app_id}/archive")
async def download_archive(app_id: str, body: ArchiveIn, user: WebAppUser = Depends(manager_user)):
    app = application(app_id)
    panel.accessible(store, app, user.telegram_id)
    catalog = panel.file_catalog(store, app)
    if any(file_id not in catalog for file_id in body.file_ids):
        raise HTTPException(404, "Один из файлов недоступен")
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
