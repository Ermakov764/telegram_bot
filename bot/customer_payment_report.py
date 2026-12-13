"""Общая финализация report-paid (чат и Mini App)."""

from __future__ import annotations

import logging

from aiogram import Bot

from bot.formatting import escape_html
from bot.payment_receipt_delivery import send_payment_receipt_to_managers
from bot.payment_receipt_util import make_receipt_bundle, receipt_file_entries
from bot.storage import ApplicationDraft, store, utc_now_iso

log = logging.getLogger("customer_payment_report")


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
    from bot.panel_feed import touch_manager_panel_feed

    touch_manager_panel_feed()


def payment_submitted_customer_html(app: ApplicationDraft) -> str:
    topic = escape_html((app.topic or "—")[:120])
    num = escape_html(app.customer_number or app.id[:8])
    return (
        "<b>Оплата отправлена на проверку</b>\n"
        f"Заявка <code>{num}</code> · {topic}\n\n"
        "Ожидайте ответа менеджера."
    )


def payment_submitted_customer_plain(app: ApplicationDraft) -> str:
    topic = (app.topic or "—")[:120]
    return (
        f"Оплата по заявке #{app.id[:8]} «{topic}» "
        "отправлена на подтверждение. Ожидайте ответа менеджера."
    )


async def notify_customer_payment_submitted(
    bot: Bot,
    app: ApplicationDraft,
    *,
    customer_telegram_id: int | None = None,
) -> None:
    cid = customer_telegram_id if customer_telegram_id is not None else app.customer_telegram_id
    plain = payment_submitted_customer_plain(app)
    store.push_customer_message(
        cid,
        plain,
        kind="message",
        application_id=app.id,
    )
    store.save()
    try:
        from bot.customer_payment_webapp import upsert_customer_payment_notice, customer_quote_notify_kb
        await upsert_customer_payment_notice(
            bot, app, payment_submitted_customer_html(app),
            reply_markup=customer_quote_notify_kb(app.id),
        )
        store.save()
    except Exception:
        log.exception("payment submitted notify customer app=%s", app.id[:8])


async def finalize_payment_report(
    bot: Bot,
    app: ApplicationDraft,
    receipt: dict,
    *,
    customer_telegram_id: int,
) -> ApplicationDraft:
    entries = receipt_file_entries(receipt)
    for item in entries:
        push_payment_receipt_inbox(
            app, customer_telegram_id=customer_telegram_id, receipt=item
        )
    await send_payment_receipt_to_managers(bot, app, receipt)
    fresh = store.applications.get(app.id) or app
    await notify_customer_payment_submitted(
        bot, fresh, customer_telegram_id=customer_telegram_id
    )
    return fresh


def make_receipt_record(
    *,
    file_id: str,
    kind: str,
    name: str,
    size: int,
    ufs_version_id: str | None = None,
) -> dict:
    row = {
        "file_id": file_id,
        "kind": kind,
        "name": name,
        "size": size,
        "at": utc_now_iso(),
    }
    if ufs_version_id:
        row["ufs_version_id"] = ufs_version_id
    return row