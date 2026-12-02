"""Общая финализация report-paid (чат и Mini App)."""

from __future__ import annotations

from aiogram import Bot

from bot.payment_receipt_delivery import send_payment_receipt_to_managers
from bot.storage import ApplicationDraft, store, utc_now_iso


def push_payment_receipt_inbox(
    app: ApplicationDraft, *, customer_telegram_id: int, receipt: dict
) -> None:
    store.manager_inbox.append(
        {
            "type": "message",
            "from_role": "customer",
            "from_telegram_id": customer_telegram_id,
            "text": f"Чек оплаты: {receipt['name']}",
            "application_id": app.id,
            "work_type": app.work_type_name,
            "topic": app.topic,
            "at": receipt["at"],
            "content_kind": receipt["kind"],
            "file_id": receipt["file_id"],
            "label": "payment_receipt",
        }
    )
    store.save()


async def finalize_payment_report(
    bot: Bot,
    app: ApplicationDraft,
    receipt: dict,
    *,
    customer_telegram_id: int,
) -> ApplicationDraft:
    push_payment_receipt_inbox(app, customer_telegram_id=customer_telegram_id, receipt=receipt)
    await send_payment_receipt_to_managers(bot, app, receipt)
    return store.applications.get(app.id) or app


def make_receipt_record(
    *,
    file_id: str,
    kind: str,
    name: str,
    size: int,
) -> dict:
    return {
        "file_id": file_id,
        "kind": kind,
        "name": name,
        "size": size,
        "at": utc_now_iso(),
    }