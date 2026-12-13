"""Revocable, application-scoped links for customer material uploads."""

from bot.domain_statuses import TERMINAL_STATUSES
import asyncio
import hashlib
import secrets
from pathlib import PurePath
from uuid import uuid4

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, Response

from bot import manager_panel as panel
from bot.config import settings
from bot.app_locks import application_lock
from bot.storage import store, utc_now_iso
from bot.upload_quota import reserve_upload_bytes

router = APIRouter()


def linked_application(token):
    if len(token) != 43:
        raise HTTPException(404, "Ссылка недоступна")
    app = next((item for item in store.applications.values() if secrets.compare_digest(item.manager_panel.get("share_token", ""), token)), None)
    if not app or app.status in TERMINAL_STATUSES or app.manager_panel.get("share_expires_at", "") <= utc_now_iso():
        raise HTTPException(404, "Ссылка истекла или отозвана. Обратитесь к менеджеру")
    return app


@router.get("/materials/{token}", response_class=HTMLResponse)
async def materials_page(token: str):
    from pathlib import Path
    linked_application(token)
    path = Path(__file__).resolve().parent.parent / "webapp" / "manager_v2" / "materials.html"
    return HTMLResponse(path.read_text(), headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff"})


@router.get("/api/materials/{token}")
async def materials_status(token: str):
    app = linked_application(token)
    catalog = panel.file_catalog(store, app)
    materials = app.manager_panel.get("materials", {})
    return {
        "title": app.topic,
        "number": app.id[:8],
        "files": [
            {
                "id": key,
                "name": item["name"],
                "size": item.get("size") or 0,
                "status": materials.get(key, {}).get("status", "new"),
                "reason": materials.get(key, {}).get("rejectReason", ""),
            }
            for key, item in catalog.items()
            if item["category"] == "material"
            and "заказчик" in item.get("source", "").lower()
            and materials.get(key, {}).get("status") != "deleted"
        ],
    }


def _customer_material_entry(app, catalog, key):
    materials = app.manager_panel.get("materials", {})
    item = catalog.get(key)
    if not item or item["category"] != "material":
        raise HTTPException(404, "Файл недоступен")
    if "заказчик" not in item.get("source", "").lower():
        raise HTTPException(403, "Файл недоступен")
    if materials.get(key, {}).get("status") == "deleted":
        raise HTTPException(404, "Файл удалён")
    return item


@router.get("/api/materials/{token}/files/{file_id}/download")
async def download_customer_material(token: str, file_id: str):
    from bot.bot_client import with_bot as _with_bot
    from bot.catalog_file_bytes import download_catalog_item_bytes

    app = linked_application(token)
    catalog = panel.file_catalog(store, app)
    item = _customer_material_entry(app, catalog, file_id)
    async def load(bot):
        return await download_catalog_item_bytes(bot, app, item)

    raw, mime, filename = await _with_bot(load)
    from bot.webapp_files import content_disposition_filename as _content_disposition_filename

    name = item.get("name") or filename
    return Response(
        raw,
        media_type=mime or "application/octet-stream",
        headers={
            "Content-Disposition": _content_disposition_filename(name, inline=False),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.post("/api/materials/{token}")
async def upload_materials(token: str, files: list[UploadFile] = File(...), comment: str = Form(""), operation_id: str = Form(...)):
    from bot.bot_client import with_bot as _with_bot
    from bot.payment_receipt_upload import store_receipt_in_telegram
    from bot.manager_chat import resolve_content_mime
    app = linked_application(token)
    if not 1 <= len(files) <= 10 or len(comment) > 2000 or not 1 <= len(operation_id) <= 100:
        raise HTTPException(422, "Проверьте количество файлов и комментарий")
    limit = min(settings.customer_max_file_mb, 20) * 1024 * 1024
    buffers = []
    for file in files:
        raw = await file.read(limit + 1)
        if not raw or len(raw) > limit:
            raise HTTPException(413, "Файл должен иметь размер от 1 байта до 20 МБ")
        name = PurePath((file.filename or "file").replace("\\", "/")).name[:200]
        from bot.upload_safety import assert_upload_allowed

        assert_upload_allowed(name, mime=file.content_type or "", raw=raw)
        buffers.append((raw, name))
    fingerprint = hashlib.sha256(comment.encode())
    for raw, name in buffers:
        fingerprint.update(name.encode())
        fingerprint.update(hashlib.sha256(raw).digest())
    reserve_upload_bytes(app.manager_panel, sum(len(raw) for raw, _ in buffers))
    async with application_lock(app.id):
        linked_application(token)
        operations = app.manager_panel.setdefault("customer_uploads", {})
        operation = operations.setdefault(operation_id, {"fingerprint": fingerprint.hexdigest(), "ids": []})
        if operation["fingerprint"] != fingerprint.hexdigest():
            raise HTTPException(409, "Идентификатор загрузки уже использован для других файлов")
        uploaded = operation["ids"]
        from bot.file_service_client import ufs_enabled
        from bot.ufs_upload import mirror_to_ufs_or_fail

        async def send(bot):
            for raw, name in buffers[len(uploaded):]:
                linked_application(token)
                file_id = f"{app.id}_{uuid4().hex[:20]}"
                item = {
                    "id": file_id,
                    "name": name,
                    "size": len(raw),
                    "mime": resolve_content_mime(raw, "", name),
                    "category": "material",
                    "source": "Ссылка · заказчик",
                    "hash": hashlib.sha256(raw).hexdigest(),
                    "at": utc_now_iso(),
                    "comment": comment,
                }
                if ufs_enabled():
                    version_id = await mirror_to_ufs_or_fail(
                        scope_id=app.id,
                        actor_id=f"customer:{app.customer_telegram_id}",
                        name=name,
                        raw=raw,
                        idempotency_key=f"{operation_id}:{name}:{item['hash']}",
                        source="customer_link",
                    )
                    item["ufs_version_id"] = version_id
                    item["file_id"] = f"ufs:{version_id}"
                    item["kind"] = "document"
                else:
                    telegram_id, kind = await store_receipt_in_telegram(
                        bot, app.customer_telegram_id, raw, name, as_photo=False
                    )
                    item["file_id"] = telegram_id
                    item["kind"] = kind
                app.manager_panel.setdefault("files", []).append(item)
                uploaded.append(file_id)
                store.save()

        if ufs_enabled():
            await send(None)
        else:
            await _with_bot(send)
        if not app.manager_panel.get("customer_upload_notified", {}).get(operation_id):
            manager_id = panel.owner(store, app)
            bucket = app.manager_panel.setdefault("unread", {}).setdefault(str(manager_id), {})
            if isinstance(bucket, bool):
                bucket = {"customer": True}
                app.manager_panel["unread"][str(manager_id)] = bucket
            else:
                bucket["customer"] = True
            panel.audit(app, app.customer_telegram_id, f"Заказчик загрузил материалов: {len(uploaded)}")
            app.manager_panel.setdefault("customer_upload_notified", {})[operation_id] = True
            if manager_id:
                from bot.crm_outbox import append_manager_outbox

                append_manager_outbox(
                    app,
                    kind="manager_materials",
                    recipient=manager_id,
                    text=f"Заказчик загрузил {len(uploaded)} файлов по заявке {app.id[:8]}. Проверьте материалы в панели.",
                )
            store.save()
            panel.bump_panel_sequence()
    return await materials_status(token)
