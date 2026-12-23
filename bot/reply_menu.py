"""Reply-меню: клавиатура без лишних плашек в ленте."""

from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.types import Message

from bot.menu_kb import main_menu_for_user
from bot.storage import store

log = logging.getLogger("reply_menu")

_MENU_FALLBACK_TEXT = "Выберите действие в меню."
_AFTER_CHAT_TEXT = "Диалог завершён."


def remember_menu_anchor(
    user_id: int,
    message_id: int,
    *,
    ephemeral: bool = False,
    dismiss_on_nav: bool = False,
) -> None:
    store.set_customer_menu_anchor(
        user_id, message_id, ephemeral=ephemeral, dismiss_on_nav=dismiss_on_nav
    )


async def _drop_ephemeral_menu_anchor(
    bot: Bot, chat_id: int, user_id: int
) -> None:
    if not (store.customer_menu_anchor_ephemeral(user_id) or store.customer_menu_dismiss_on_nav_pending(user_id)):
        return
    old = store.get_customer_menu_anchor(user_id)
    if not old:
        return
    try:
        await bot.delete_message(chat_id=chat_id, message_id=old)
    except TelegramBadRequest:
        pass


async def _anchor_message_exists(
    bot: Bot, chat_id: int, message_id: int
) -> bool:
    try:
        await bot.edit_message_reply_markup(
            chat_id=chat_id,
            message_id=message_id,
        )
        return True
    except TelegramBadRequest as exc:
        low = (exc.message or "").lower()
        if "not found" in low:
            return False
        return True


async def recover_customer_menu_keyboard(
    bot: Bot, chat_id: int, user_id: int
) -> bool:
    if store.get_role(user_id) != "customer":
        return False
    kb = main_menu_for_user(user_id)
    mid = store.get_customer_menu_anchor(user_id)
    if mid and await _anchor_message_exists(bot, chat_id, mid):
        return True
    if mid:
        store.clear_customer_menu_anchor(user_id)
    try:
        sent = await bot.send_message(
            chat_id, _AFTER_CHAT_TEXT, reply_markup=kb
        )
    except TelegramBadRequest as exc:
        log.warning("menu recover failed user=%s: %s", user_id, exc.message)
        return False
    remember_menu_anchor(user_id, sent.message_id, ephemeral=False)
    store.set_customer_menu_badge_shown(
        user_id, store.customer_unread_total(user_id)
    )
    return True


async def refresh_customer_main_menu_keyboard(
    bot: Bot,
    chat_id: int,
    user_id: int,
    *,
    anchor: Message | None = None,
    force: bool = False,
) -> bool:
    """Вернуть reply-меню без текста «Диалог завершён.» (после удаления плашки и т.п.)."""
    if store.get_role(user_id) != "customer":
        return False
    mid = store.get_customer_menu_anchor(user_id)
    if (
        not force
        and mid
        and await _anchor_message_exists(bot, chat_id, mid)
    ):
        store.set_customer_menu_badge_shown(
            user_id, store.customer_unread_total(user_id)
        )
        return True
    kb = main_menu_for_user(user_id)
    await _drop_ephemeral_menu_anchor(bot, chat_id, user_id)
    if mid:
        store.clear_customer_menu_anchor(user_id)
    for text in ("\u200b", "\u2007", _MENU_FALLBACK_TEXT):
        try:
            if anchor:
                sent = await anchor.answer(text, reply_markup=kb)
            else:
                sent = await bot.send_message(chat_id, text, reply_markup=kb)
            remember_menu_anchor(user_id, sent.message_id, ephemeral=True)
            store.set_customer_menu_badge_shown(
                user_id, store.customer_unread_total(user_id)
            )
            return True
        except TelegramBadRequest as exc:
            log.debug("refresh main menu text %r: %s", text, exc.message)
    return False


async def clear_finish_dialog_plaque(
    bot: Bot, chat_id: int, user_id: int, *, anchor: Message | None = None
) -> None:
    """Удалить «Диалог завершён.» при следующем пункте меню."""
    mid = store.take_customer_finish_plaque(user_id)
    if not mid and store.customer_menu_dismiss_on_nav_pending(user_id):
        plaque_anchor = store.get_customer_menu_anchor(user_id)
        if plaque_anchor:
            mid = int(plaque_anchor)
    if not mid:
        store.clear_customer_menu_dismiss_on_nav(user_id)
        return
    deleted = False
    try:
        await bot.delete_message(chat_id=chat_id, message_id=mid)
        deleted = True
    except TelegramBadRequest as exc:
        log.debug("finish plaque delete mid=%s: %s", mid, exc.message)
    store.clear_customer_menu_dismiss_on_nav(user_id)
    if store.get_customer_menu_anchor(user_id) == mid:
        store.clear_customer_menu_anchor(user_id)
    if deleted:
        await refresh_customer_main_menu_keyboard(
            bot, chat_id, user_id, anchor=anchor, force=True
        )
    elif not store.get_customer_menu_anchor(user_id):
        await refresh_customer_main_menu_keyboard(
            bot, chat_id, user_id, anchor=anchor
        )


async def dismiss_finish_dialog_plaque(
    bot: Bot, chat_id: int, user_id: int
) -> None:
    await clear_finish_dialog_plaque(bot, chat_id, user_id)


async def _attach_main_menu_reply(
    bot: Bot,
    chat_id: int,
    user_id: int,
    *,
    anchor: Message | None = None,
    text: str,
    ephemeral: bool = False,
) -> bool:
    kb = main_menu_for_user(user_id)
    await _drop_ephemeral_menu_anchor(bot, chat_id, user_id)
    try:
        if anchor:
            sent = await anchor.answer(text, reply_markup=kb)
        else:
            sent = await bot.send_message(chat_id, text, reply_markup=kb)
    except TelegramBadRequest as exc:
        log.warning("attach main menu failed user=%s: %s", user_id, exc.message)
        return False
    dismiss = text == _AFTER_CHAT_TEXT
    remember_menu_anchor(
        user_id, sent.message_id, ephemeral=True, dismiss_on_nav=dismiss
    )
    if dismiss:
        store.set_customer_finish_plaque(user_id, sent.message_id)
    store.set_customer_menu_badge_shown(
        user_id, store.customer_unread_total(user_id)
    )
    return True


async def sync_customer_main_menu_keyboard(
    bot: Bot,
    chat_id: int,
    user_id: int,
    *,
    anchor: Message | None = None,
    notice: str | None = None,
) -> bool:
    if notice is None:
        return True
    return await _attach_main_menu_reply(
        bot, chat_id, user_id, anchor=anchor, text=notice, ephemeral=False
    )


async def restore_customer_main_menu(
    bot: Bot,
    chat_id: int,
    user_id: int,
    *,
    anchor: Message | None = None,
    notice: str | None = None,
    force: bool = False,
) -> bool:
    if store.get_role(user_id) != "customer":
        return False
    if notice is None:
        return await refresh_customer_main_menu_keyboard(
            bot, chat_id, user_id, anchor=anchor, force=force
        )
    return await _attach_main_menu_reply(
        bot,
        chat_id,
        user_id,
        anchor=anchor,
        text=notice,
    )


def after_chat_menu_text() -> str:
    return _AFTER_CHAT_TEXT


async def ensure_customer_menu_keyboard(
    bot: Bot, chat_id: int, user_id: int, *, force: bool = False
) -> None:
    del force
    await recover_customer_menu_keyboard(bot, chat_id, user_id)


async def refresh_customer_menu_badge(
    bot: Bot, chat_id: int, user_id: int
) -> None:
    del bot, chat_id
    if store.get_role(user_id) != "customer":
        return
    store.set_customer_menu_badge_shown(
        user_id, store.customer_unread_total(user_id)
    )


async def clear_menu_anchor_for_dialog(bot: Bot, chat_id: int, user_id: int) -> None:
    del bot, chat_id, user_id


async def delete_message_ids(
    bot: Bot, chat_id: int, message_ids: list[int] | None
) -> None:
    if not message_ids:
        return
    keep = store.get_customer_menu_anchor(chat_id)
    finish = store.customer_finish_plaque_mid.get(chat_id)
    for mid in message_ids:
        if not mid or mid == keep or mid == finish:
            continue
        try:
            await bot.delete_message(chat_id=chat_id, message_id=mid)
        except TelegramBadRequest:
            pass


async def consume_user_nav(message: Message) -> None:
    uid = message.from_user.id if message.from_user else None
    if uid:
        menu_mid = store.get_customer_menu_anchor(uid)
        if menu_mid and message.message_id == menu_mid:
            return
        finish = store.customer_finish_plaque_mid.get(uid)
        if finish and message.message_id == finish:
            return
    try:
        await message.delete(request_timeout=1)
    except (TelegramBadRequest, TelegramNetworkError):
        pass
