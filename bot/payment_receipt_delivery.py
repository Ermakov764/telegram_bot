"""Доставка чека оплаты менеджерам (форум / ЛС)."""

from __future__ import annotations

import logging

from aiogram import Bot

from bot.config import settings
from bot.customer_limits import pace_telegram_api
from bot.formatting import escape_html
from bot.forum_topics import ensure_application_forum_topic, forum_enabled
from bot.keyboards import manager_payment_review_kb

log = logging.getLogger("payment_receipt")


async def send_payment_receipt_to_managers(bot: Bot, app, receipt: dict) -> None:
    caption = (
        f"🧾 <b>Чек оплаты</b> · <code>{app.id[:8]}</code>\n"
        f"{escape_html(app.work_type_name)} — {escape_html(app.topic[:50])}\n"
        f"Клиент tg:<code>{app.customer_telegram_id}</code>\n"
        "<i>Проверьте фактическое поступление денег.</i>"
    )
    delivered_to_forum = False
    if forum_enabled() and await ensure_application_forum_topic(bot, app):
        try:
            await pace_telegram_api()
            if receipt["kind"] == "photo":
                await bot.send_photo(
                    app.forum_chat_id,
                    receipt["file_id"],
                    message_thread_id=app.forum_thread_id,
                    caption=caption,
                    reply_markup=manager_payment_review_kb(app.id),
                )
            else:
                await bot.send_document(
                    app.forum_chat_id,
                    receipt["file_id"],
                    message_thread_id=app.forum_thread_id,
                    caption=caption,
                    reply_markup=manager_payment_review_kb(app.id),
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
            await pace_telegram_api()
            if receipt["kind"] == "photo":
                await bot.send_photo(
                    manager_id,
                    receipt["file_id"],
                    caption=caption,
                    reply_markup=manager_payment_review_kb(app.id),
                )
            else:
                await bot.send_document(
                    manager_id,
                    receipt["file_id"],
                    caption=caption,
                    reply_markup=manager_payment_review_kb(app.id),
                )
        except Exception:
            log.exception(
                "payment receipt manager delivery app=%s manager=%s",
                app.id[:8],
                manager_id,
            )