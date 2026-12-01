"""Показ и листание переписки заказчика (edit_message, не спам)."""

from __future__ import annotations

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, Message

from bot.customer_dialogue import (
    customer_history_kb,
    history_page_text,
)
from bot.customer_screen_kind import message_is_customer_history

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
            return
        except TelegramBadRequest:
            try:
                text, cur, pages = history_page_text(application_id, page, per_page=1)
                await target.edit_text(
                    text, reply_markup=customer_history_kb(application_id, cur, pages)
                )
                return
            except TelegramBadRequest:
                pass
    await target.answer(text, reply_markup=kb)


async def handle_history_callback(callback: CallbackQuery, application_id: str, page: int) -> None:
    msg = callback.message
    if not isinstance(msg, Message) or not msg.text:
        await send_or_edit_history(msg, application_id, page)  # type: ignore[arg-type]
        await callback.answer()
        return
    text, cur, pages = history_page_text(application_id, page)
    kb = customer_history_kb(application_id, cur, pages)
    try:
        await msg.edit_text(text, reply_markup=kb)
    except TelegramBadRequest:
        try:
            text, cur, pages = history_page_text(application_id, page, per_page=1)
            await msg.edit_text(
                text, reply_markup=customer_history_kb(application_id, cur, pages)
            )
        except TelegramBadRequest as exc:
            await callback.answer(
                "Сообщение слишком длинное для экрана — укороченный вид",
                show_alert=True,
            )
            text, cur, pages = history_page_text(application_id, page, per_page=1)
            await msg.answer(
                text, reply_markup=customer_history_kb(application_id, cur, pages)
            )
    await callback.answer()