"""Одна карточка диалога (edit), без спама после каждого файла."""

from __future__ import annotations

import logging

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import Message

from bot.customer_chat import customer_chat_screen, customer_chat_screen_compact
from bot.customer_dialogue import customer_chat_panel_kb
from bot.customer_screen_kind import message_replaceable_nav_screen
from bot.keyboards import customer_chat_room_kb
from bot.storage import store

log = logging.getLogger("chat_panel")


def compact_deliver_flash(
    application_id: str, *, sent: int, skipped: int, album_trim: str = ""
) -> str:
    if sent == 1:
        line = f"+1 файл · {application_id[:8]}"
    else:
        line = f"+{sent} вложений"
    if skipped:
        line += f", пропущено {skipped}"
    if album_trim:
        plain = album_trim.replace("<i>", "").replace("</i>", "").strip()
        line += f" ({plain})"
    return line


def render_customer_chat_panel(
    application_id: str,
    app,
    *,
    flash: str | None = None,
    compact: bool = False,
) -> str:
    body = (
        customer_chat_screen_compact(application_id, app)
        if compact
        else customer_chat_screen(application_id, app)
    )
    if not flash:
        return body
    return f"<i>{flash}</i>\n{body}"


def _edit_benign(exc: TelegramBadRequest) -> bool:
    msg = (exc.message or "").lower()
    return "message is not modified" in msg or "exactly the same" in msg


async def refresh_customer_chat_panel(
    anchor: Message,
    *,
    uid: int,
    application_id: str,
    flash: str | None,
    compact: bool = False,
    force_new: bool = False,
) -> None:
    app = store.applications.get(application_id)
    if not app:
        return
    text = render_customer_chat_panel(
        application_id, app, flash=flash, compact=compact
    )
    bot = anchor.bot
    chat_id = anchor.chat.id
    mid = None if force_new else store.get_customer_chat_panel(uid, application_id)
    kb = customer_chat_panel_kb(application_id)
    if mid:
        try:
            await bot.edit_message_text(
                text, chat_id=chat_id, message_id=mid, reply_markup=kb
            )
            return
        except TelegramBadRequest as exc:
            if _edit_benign(exc):
                return
            log.debug("panel edit failed mid=%s: %s", mid, exc.message)
            try:
                await bot.delete_message(chat_id=chat_id, message_id=mid)
            except TelegramBadRequest:
                pass
            store.clear_customer_chat_panel(uid, application_id)
    sent = await bot.send_message(
        chat_id,
        text,
        reply_markup=kb,
    )
    store.set_customer_chat_panel(uid, application_id, sent.message_id)


async def open_customer_chat_panel(
    target: Message,
    *,
    uid: int,
    application_id: str,
    app,
) -> int | None:
    """Один экран с клавиатурой ввода и контекстом выбранной работы."""
    sent = await target.answer(
        customer_chat_screen(application_id, app),
        reply_markup=customer_chat_room_kb(),
    )
    old_ids = {
        store.pop_customer_chat_panel(uid, application_id),
        store.pop_customer_chat_hint(uid, application_id),
        store.pop_customer_nav_orphan(uid, application_id),
    }
    if message_replaceable_nav_screen(target.text):
        old_ids.add(target.message_id)
    store.set_customer_chat_panel(uid, application_id, sent.message_id)
    if store.get_customer_apps_list_mid(uid) in old_ids:
        store.clear_customer_apps_list_mid(uid)
    for message_id in old_ids:
        if message_id and message_id != sent.message_id:
            try:
                await target.bot.delete_message(
                    chat_id=target.chat.id, message_id=message_id
                )
            except TelegramBadRequest:
                pass
    return sent.message_id
