"""Клиентские HTTP-маршруты Mini App: доставки, оплата и материалы."""

from __future__ import annotations

import hashlib

from aiogram import Bot
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from bot.config import settings
from bot.customer_limits import attachment_too_large
from bot.customer_payment_report import finalize_payment_report, make_receipt_record
from bot.customer_payment_view import customer_payment_payload
from bot.domain_statuses import ApplicationStatus
from bot.manager_chat import resolve_content_mime
from bot.payment_receipt_upload import store_receipt_in_telegram
from bot.payment_receipt_util import make_receipt_bundle
from bot.storage import store, utc_now_iso
from bot.webapp_auth import WebAppUser
from bot.webapp_dependencies import get_customer_webapp_user

router = APIRouter()

_MAX_CUSTOMER_UPLOAD = 20 * 1024 * 1024


class CustomerCommentIn(BaseModel):
    comment: str = Field(default="", max_length=2000)


def _resolve_app(app_id: str):
    if app_id in store.applications:
        return store.applications[app_id]
    return store.find_by_id_prefix(app_id[:8])


def _resolve_order(order_id: str):
    if order_id in store.orders:
        return store.orders[order_id]
    return store.find_order_by_id_prefix(order_id[:8])


async def _with_bot(coro):
    from bot.bot_client import with_bot

    return await with_bot(coro)


@router.get("/api/customer/orders/{order_id}/deliveries")
async def get_customer_order_deliveries(
    order_id: str,
    user: WebAppUser = Depends(get_customer_webapp_user),
) -> dict:
    from bot.manager_delivery_service import customer_delivery_slots

    order = _resolve_order(order_id)
    if not order or order.customer_telegram_id != user.telegram_id:
        raise HTTPException(404, "Заказ не найден")
    deliveries = []
    for submission in store.submissions_for_order(order.id):
        manifest = submission.get("delivery") or {}
        if not manifest.get("completed") and not manifest.get("files"):
            continue
        deliveries.append(
            {
                "submissionId": submission["id"],
                "version": submission.get("version"),
                "stage": submission.get("stage", 0),
                "completedAt": manifest.get("time"),
                "note": manifest.get("note", ""),
                "files": [
                    {
                        "slot": row.get("slot"),
                        "name": row.get("name"),
                        "catalogId": row.get("catalog_id"),
                    }
                    for row in customer_delivery_slots(submission)
                ],
            }
        )
    return {"orderId": order.id, "deliveries": deliveries}


@router.get("/api/customer/applications/{app_id}/payment")
async def get_customer_payment_view(
    app_id: str,
    user: WebAppUser = Depends(get_customer_webapp_user),
) -> dict:
    app = _resolve_app(app_id)
    if not app or app.customer_telegram_id != user.telegram_id:
        raise HTTPException(404, "Заявка не найдена")
    return customer_payment_payload(app)



@router.post("/api/customer/applications/{app_id}/quote/accept")
async def post_customer_accept_quote(
    app_id: str,
    user: WebAppUser = Depends(get_customer_webapp_user),
) -> dict:
    app = _resolve_app(app_id)
    if not app or app.customer_telegram_id != user.telegram_id:
        raise HTTPException(404, "Заявка не найдена")
    updated, error = store.accept_quote(app.id, user.telegram_id)
    if not updated:
        raise HTTPException(409, error or "Цена недоступна")
    return {"application": customer_payment_payload(updated)}


@router.post("/api/customer/applications/{app_id}/materials/submit")
async def post_customer_submit_materials(
    app_id: str,
    user: WebAppUser = Depends(get_customer_webapp_user),
) -> dict:
    app = _resolve_app(app_id)
    if not app or app.customer_telegram_id != user.telegram_id:
        raise HTTPException(404, "Заявка не найдена")
    updated, error = store.submit_materials(app.id, user.telegram_id)
    if not updated:
        raise HTTPException(409, error or "Материалы сейчас не ожидаются")
    return {"application_id": updated.id, "status": updated.status}


@router.post("/api/customer/applications/{app_id}/payment/extend-request")
async def post_customer_payment_extend_request(
    app_id: str,
    body: CustomerCommentIn,
    user: WebAppUser = Depends(get_customer_webapp_user),
) -> dict:
    app = _resolve_app(app_id)
    if not app or app.customer_telegram_id != user.telegram_id:
        raise HTTPException(404, "Заявка не найдена")
    if app.status != ApplicationStatus.AWAITING_PAYMENT:
        raise HTTPException(409, "Оплата сейчас не ожидается")
    store._create_work_task(
        "payment_extend",
        "application",
        app.id,
        priority=6,
        preview=f"Заказчик просит продлить срок оплаты: {body.comment[:300]}",
    )
    app.reminder_flags["payment_extend_requested"] = utc_now_iso()
    store.save()
    return {"ok": True, "application_id": app.id}


@router.post("/api/customer/applications/{app_id}/report-paid")
async def post_customer_report_paid(
    app_id: str,
    file: UploadFile | None = File(None),
    files: list[UploadFile] = File(default=[]),
    user: WebAppUser = Depends(get_customer_webapp_user),
    payment_stage: int | None = Form(None),
) -> dict:
    app = _resolve_app(app_id)
    if not app or app.customer_telegram_id != user.telegram_id:
        raise HTTPException(404, "Заявка не найдена")
    if app.status != ApplicationStatus.AWAITING_PAYMENT:
        raise HTTPException(400, "Сейчас оплата не ожидается")
    if store.has_open_payment_verify(app.id):
        raise HTTPException(409, "Оплата уже на проверке")
    if app.payment_stages and payment_stage != app.current_stage:
        raise HTTPException(409, "Часть работы изменилась. Откройте актуальную карточку оплаты")
    receipt_version = app.payment_receipt_version
    uploads: list[UploadFile] = []
    if file is not None:
        uploads.append(file)
    uploads.extend(files or [])
    if not uploads:
        raise HTTPException(400, "Прикрепите хотя бы один файл")
    if len(uploads) > 3:
        raise HTTPException(400, "Не больше 3 файлов за раз")

    async def run(bot: Bot) -> dict:
        records: list[dict] = []
        for up in uploads:
            raw = await up.read()
            if not raw:
                raise HTTPException(400, "Пустой файл")
            if len(raw) > _MAX_CUSTOMER_UPLOAD:
                raise HTTPException(413, f"Файл больше {settings.customer_max_file_mb} МБ")
            if attachment_too_large(len(raw)):
                raise HTTPException(413, f"Файл больше {settings.customer_max_file_mb} МБ")
            filename = (up.filename or "receipt").strip()[:200] or "receipt"
            mime = resolve_content_mime(
                raw,
                (up.content_type or "").split(";", 1)[0].strip(),
                filename,
            )
            from bot.file_service_client import ufs_enabled
            from bot.ufs_file_ref import ufs_file_id
            from bot.ufs_upload import mirror_to_ufs_or_fail

            if ufs_enabled():
                digest = hashlib.sha256(raw).hexdigest()
                version_id = await mirror_to_ufs_or_fail(
                    scope_id=app.id,
                    actor_id=user.telegram_id,
                    name=filename,
                    raw=raw,
                    idempotency_key=f"customer-payment:{app.id}:{digest}",
                    source="customer_payment",
                )
                records.append(
                    make_receipt_record(
                        file_id=ufs_file_id(version_id),
                        kind="document",
                        name=filename,
                        size=len(raw),
                        ufs_version_id=version_id,
                    )
                )
                continue
            as_photo = mime.startswith("image/") and not filename.lower().endswith(".pdf")
            file_id, kind = await store_receipt_in_telegram(
                bot, user.telegram_id, raw, filename, as_photo=as_photo
            )
            records.append(
                make_receipt_record(
                    file_id=file_id,
                    kind=kind,
                    name=filename,
                    size=len(raw),
                )
            )
        receipt = make_receipt_bundle(records)
        if app.payment_stages and (
            payment_stage != app.current_stage
            or receipt_version != app.payment_receipt_version
        ):
            raise HTTPException(409, "Платёж изменился. Откройте актуальную карточку оплаты")
        updated = store.report_payment(app.id, receipt=receipt)
        if not updated:
            raise HTTPException(409, "Оплата уже на проверке")
        await finalize_payment_report(
            bot, updated, receipt, customer_telegram_id=user.telegram_id
        )
        fresh = store.applications.get(app.id) or updated
        return customer_payment_payload(fresh)

    return await _with_bot(run)

