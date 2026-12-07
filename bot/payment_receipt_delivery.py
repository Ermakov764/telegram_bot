"""Доставка чека оплаты менеджерам (форум / ЛС)."""

from __future__ import annotations

import logging

from aiogram import Bot

from bot.config import settings
from bot.telegram_pace import pace_telegram_api
from bot.formatting import escape_html
from bot.forum_topics import ensure_application_forum_topic, forum_enabled
from bot.keyboards import manager_payment_review_kb
from bot.payment_receipt_util import receipt_file_entries

log = logging.getLogger("payment_receipt")


async def _send_receipt_file(
    bot: Bot,
    *,
    chat_id: int,
    receipt: dict,
    caption: str | None,
    reply_markup,
    thread_id: int | None = None,
) -> None:
    await pace_telegram_api()
    kwargs: dict = {}
    if thread_id is not None:
        kwargs["message_thread_id"] = thread_id
    if reply_markup is not None:
        kwargs["reply_markup"] = reply_markup
    if caption:
        kwargs["caption"] = caption
    if receipt["kind"] == "photo":
        await bot.send_photo(chat_id, receipt["file_id"], **kwargs)
    else:
        await bot.send_document(chat_id, receipt["file_id"], **kwargs)


async def send_payment_receipt_to_managers(bot: Bot, app, receipt: dict) -> None:
    files = receipt_file_entries(receipt)
    if not files:
        return
    caption = (
        f"<b>Чек оплаты</b> · <code>{app.id[:8]}</code>\n"
        f"{escape_html(app.work_type_name)} — {escape_html(app.topic[:50])}\n"
        f"Клиент tg:<code>{app.customer_telegram_id}</code>\n"
        "<i>Проверьте фактическое поступление денег.</i>"
    )
    if app.payment_stages:
        stage = app.payment_stages[app.current_stage]
        caption += f"\nПлатёж {app.current_stage + 1} из {len(app.payment_stages)}: <b>{stage['amount_rub']} ₽</b>"
    kb = manager_payment_review_kb(app.id, app.payment_receipt_version if app.payment_stages else "")
    delivered_to_forum = False
    if forum_enabled() and await ensure_application_forum_topic(bot, app):
        try:
            for i, item in enumerate(files):
                cap = caption if i == 0 else None
                rm = kb if i == 0 else None
                await _send_receipt_file(
                    bot,
                    chat_id=app.forum_chat_id,
                    receipt=item,
                    caption=cap,
                    reply_markup=rm,
                    thread_id=app.forum_thread_id,
                )
            delivered_to_forum = True
        except Exception:
            log.exception("payment receipt forum delivery app=%s", app.id[:8])
    if delivered_to_forum:
        return
    for manager_id in settings.manager_ids():
        if manager_id == app.customer_telegram_id:
            continue
        try:
            for i, item in enumerate(files):
                cap = caption if i == 0 else None
                rm = kb if i == 0 else None
                await _send_receipt_file(
                    bot,
                    chat_id=manager_id,
                    receipt=item,
                    caption=cap,
                    reply_markup=rm,
                )
        except Exception:
            log.exception(
                "payment receipt manager delivery app=%s manager=%s",
                app.id[:8],
                manager_id,
            )
