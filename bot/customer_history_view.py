"""Показ и листание переписки заказчика (edit_message, не спам)."""

from __future__ import annotations

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, Message

from bot.customer_dialogue import (
    customer_history_kb,
    history_page_text,
)
from bot.customer_screen_kind import message_is_customer_history  # noqa: F401
from bot.storage import store
from bot.reply_menu import delete_message_ids


async def remember_history(target, application_id, message_id):
    app = store.applications.get(application_id)
    if not app:
        return
    uid = app.customer_telegram_id
    old = store.get_customer_apps_list_mid(uid)
    if old and old != message_id:
        await delete_message_ids(target.bot, target.chat.id, [old])
    store.set_customer_apps_list_mid(uid, message_id)


async def send_or_edit_history(
    target: Message,
    application_id: str,
    page: int,
    *,
    prefer_edit: bool = False,
) -> None:
    text, cur, pages = history_page_text(application_id, page)
    kb = customer_history_kb(application_id, cur, pages)
    if prefer_edit:
        try:
            await target.edit_text(text, reply_markup=kb)
            await remember_history(target, application_id, target.message_id)
            return
        except TelegramBadRequest:
            try:
                text, cur, pages = history_page_text(application_id, page, per_page=1)
                await target.edit_text(
                    text, reply_markup=customer_history_kb(application_id, cur, pages)
                )
                await remember_history(target, application_id, target.message_id)
                return
            except TelegramBadRequest:
                pass
    sent = await target.answer(text, reply_markup=kb)
    await remember_history(target, application_id, sent.message_id)


async def handle_history_callback(
    callback: CallbackQuery, application_id: str, page: int
) -> None:
    msg = callback.message
    if not isinstance(msg, Message) or not msg.text:
        await send_or_edit_history(msg, application_id, page)  # type: ignore[arg-type]
        await callback.answer()
        return
    text, cur, pages = history_page_text(application_id, page)
    kb = customer_history_kb(application_id, cur, pages)
    try:
        await msg.edit_text(text, reply_markup=kb)
        await remember_history(msg, application_id, msg.message_id)
    except TelegramBadRequest:
        try:
            text, cur, pages = history_page_text(application_id, page, per_page=1)
            await msg.edit_text(
                text, reply_markup=customer_history_kb(application_id, cur, pages)
            )
            await remember_history(msg, application_id, msg.message_id)
        except TelegramBadRequest:
            await callback.answer(
                "Сообщение слишком длинное для экрана — укороченный вид",
                show_alert=True,
            )
            text, cur, pages = history_page_text(application_id, page, per_page=1)
            sent = await msg.answer(
                text, reply_markup=customer_history_kb(application_id, cur, pages)
            )
            await remember_history(msg, application_id, sent.message_id)
    await callback.answer()
