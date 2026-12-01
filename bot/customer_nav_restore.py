"""Уборка карточки / панели диалога при выходе из чата."""

from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest

from bot.storage import store

log = logging.getLogger("nav_restore")


async def drop_customer_chat_hint(bot: Bot, chat_id: int, uid: int, application_id: str) -> None:
    mid = store.pop_customer_chat_hint(uid, application_id)
    if not mid:
        return
    try:
        await bot.delete_message(chat_id=chat_id, message_id=mid)
    except TelegramBadRequest as exc:
        log.debug("hint delete failed mid=%s: %s", mid, exc.message)


async def _delete_mids(bot: Bot, chat_id: int, mids: set[int]) -> None:
    for mid in mids:
        try:
            await bot.delete_message(chat_id=chat_id, message_id=int(mid))
        except TelegramBadRequest as exc:
            log.debug("dismiss delete failed mid=%s: %s", mid, exc.message)


async def restore_customer_nav_after_chat_exit(
    bot: Bot,
    chat_id: int,
    uid: int,
    application_id: str,
    *,
    extra_message_ids: list[int] | None = None,
) -> None:
    """
    Панель 💬 не удалять вслепую: вернуть список «Мои заявки» или карточку заявки,
  чтобы якорь списка не пропадал и не оставался старый снимок в истории.
    """
    panel_mid = store.pop_customer_chat_panel(uid, application_id)
    orphan_mid = store.pop_customer_nav_orphan(uid, application_id)
    hint_mid = store.pop_customer_chat_hint(uid, application_id)

    keep: set[int] = set()
    if panel_mid:
        keep.add(int(panel_mid))

    list_anchor = store.get_customer_apps_list_mid(uid)
    if panel_mid:
        pm = int(panel_mid)
        if list_anchor and int(list_anchor) == pm:
            from bot.customer_apps_list import (
                edit_customer_apps_list,
                send_customer_apps_list,
            )

            if await edit_customer_apps_list(bot, chat_id, pm, uid, "active", 0):
                store.retain_customer_apps_list_mid(uid, pm)
            else:
                store.clear_customer_apps_list_mid(uid)
                await send_customer_apps_list(bot, chat_id, uid, "active", 0)
        else:
            from bot.customer_dialogue import (
                customer_app_kb,
                customer_application_screen,
            )

            screen = customer_application_screen(application_id, just_opened=False)
            kb = customer_app_kb(application_id)
            try:
                await bot.edit_message_text(
                    screen, chat_id=chat_id, message_id=pm, reply_markup=kb
                )
            except TelegramBadRequest as exc:
                log.debug("restore card on panel failed mid=%s: %s", pm, exc.message)
                keep.discard(pm)
                try:
                    await bot.delete_message(chat_id=chat_id, message_id=pm)
                except TelegramBadRequest:
                    pass

    trash: set[int] = set()
    if orphan_mid:
        trash.add(int(orphan_mid))
    if hint_mid:
        trash.add(int(hint_mid))
    if extra_message_ids:
        for mid in extra_message_ids:
            if mid:
                mid_i = int(mid)
                if mid_i not in keep:
                    trash.add(mid_i)
    await _delete_mids(bot, chat_id, trash)


async def dismiss_customer_nav_on_chat_exit(
    bot: Bot,
    chat_id: int,
    uid: int,
    application_id: str,
    *,
    extra_message_ids: list[int] | None = None,
) -> None:
    """Устарело: используйте restore_customer_nav_after_chat_exit."""
    await restore_customer_nav_after_chat_exit(
        bot,
        chat_id,
        uid,
        application_id,
        extra_message_ids=extra_message_ids,
    )