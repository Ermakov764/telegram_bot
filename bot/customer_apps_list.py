"""Список заявок заказчика: только активные (архив — у заказов)."""

from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot import customer_list_access
from bot.customer_screen_kind import message_is_customer_apps_list  # noqa: F401
from bot.keyboards import customer_app_list_label
from bot.storage import store

log = logging.getLogger("apps_list")

APPS_PER_PAGE = 10


async def _apps_for_mode(uid: int, mode: str) -> list:
    if mode == "unread":
        return await customer_list_access.list_unread_apps(uid)
    return await customer_list_access.list_active_apps(uid)


async def _orders_by_app(uid: int) -> dict:
    return {o.application_id: o for o in await customer_list_access.list_orders(uid)}


def _sorted_apps(apps: list, orders_by_app: dict) -> list:
    return sorted(
        apps,
        key=lambda x: (bool((order := orders_by_app.get(x.id)) and order.status == "delivered" and not any(d.get("status") == "open" for d in order.disputes)), x.customer_unread_manager, x.created_at),
        reverse=True,
    )


async def customer_apps_list_text(uid: int, mode: str, page: int, apps: list, orders_by_app: dict) -> tuple[str, int, int, int]:
    apps = _sorted_apps(apps, orders_by_app)
    total = len(apps)
    if not total and mode == "unread":
        return "<b>Сообщения</b>\nВсе сообщения прочитаны.", 0, 1, 0
    if not total:
        return "<b>Активные заявки</b>\nНет активных. «Новая заявка».", 0, 1, 0
    pages = max(1, (total + APPS_PER_PAGE - 1) // APPS_PER_PAGE)
    page = max(0, min(page, pages - 1))
    lines = [
        "<b>Сообщения</b>" if mode == "unread" else "<b>Активные заявки</b>",
        "Переписка и оплата — внутри карточки заявки.",
        "<i>Завершённые работы — в «Мои заказы» → Закрытые.</i>",
    ]
    if mode == "active":
        total_unread = await customer_list_access.unread_total(uid)
        if total_unread:
            n_apps = len(await customer_list_access.list_unread_apps(uid))
            lines.append(
                f"Непрочитанных: <b>{total_unread}</b> "
                f"(в {n_apps} заявк{'ах' if n_apps > 1 else 'е'})"
            )
    lines.append(
        f"<i>Стр. {page + 1}/{pages} · заявок: {total} · до {APPS_PER_PAGE} на экран</i>"
    )
    lines.append("Выберите:")
    return "\n".join(lines), page, pages, total


def customer_apps_list_kb(
    mode: str,
    apps: list,
    *,
    page: int,
    pages: int,
    orders_by_app: dict,
) -> InlineKeyboardMarkup:
    sorted_apps = _sorted_apps(apps, orders_by_app)
    start = page * APPS_PER_PAGE
    chunk = sorted_apps[start : start + APPS_PER_PAGE]
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text="Мои заказы",
                callback_data="cust:olist:active:0",
            ),
        ],
    ]
    for app in chunk:
        rows.append(
            [
                InlineKeyboardButton(
                    text=customer_app_list_label(app),
                    callback_data=f"cust:open:{app.id[:8]}",
                )
            ]
        )
    nav: list[InlineKeyboardButton] = []
    if page > 0:
        nav.append(
            InlineKeyboardButton(
                text="Назад",
                callback_data=f"cust:list:{mode}:{page - 1}",
            )
        )
    if page < pages - 1:
        nav.append(
            InlineKeyboardButton(
                text="Вперёд",
                callback_data=f"cust:list:{mode}:{page + 1}",
            )
        )
    if nav:
        rows.append(nav)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _list_edit_benign(exc: TelegramBadRequest) -> bool:
    msg = (exc.message or "").lower()
    return "message is not modified" in msg or "exactly the same" in msg


async def _delete_list_message(
    bot: Bot, chat_id: int, message_id: int | None
) -> bool:
    if not message_id:
        return False
    try:
        await bot.delete_message(chat_id=chat_id, message_id=int(message_id))
        return True
    except TelegramBadRequest as exc:
        log.debug("delete list mid=%s: %s", message_id, exc.message)
        return False


async def purge_pick_app_plaque(bot: Bot, chat_id: int, uid: int) -> None:
    mid = store.get_customer_pick_app_mid(uid)
    if mid:
        await _delete_list_message(bot, chat_id, mid)
    store.clear_customer_pick_app_mid(uid)


async def purge_other_list_plaques(
    bot: Bot,
    chat_id: int,
    uid: int,
    *,
    keep: int | None,
    keep_pick_app: bool = False,
) -> None:
    if not keep_pick_app:
        await purge_pick_app_plaque(bot, chat_id, uid)
    for mid in store.all_customer_apps_list_mids(uid):
        if keep is None or mid != keep:
            await _delete_list_message(bot, chat_id, mid)
    if keep is not None:
        store.retain_customer_apps_list_mid(uid, keep)
    else:
        store.clear_customer_apps_list_mid(uid)


async def _list_payload(
    uid: int, mode: str, page: int
) -> tuple[str, int, int, int, list, InlineKeyboardMarkup]:
    apps = await _apps_for_mode(uid, mode)
    orders_by_app = await _orders_by_app(uid)
    text, page, pages, total = await customer_apps_list_text(uid, mode, page, apps, orders_by_app)
    kb = customer_apps_list_kb(mode, apps, page=page, pages=pages, orders_by_app=orders_by_app)
    return text, page, pages, total, apps, kb


async def edit_customer_apps_list(
    bot: Bot,
    chat_id: int,
    message_id: int,
    uid: int,
    mode: str,
    page: int = 0,
) -> bool:
    """Обновить список на месте. False — сообщение уже нельзя редактировать."""
    text, _, _, _, _, kb = await _list_payload(uid, mode, page)
    mid = int(message_id)
    try:
        await bot.edit_message_text(
            text,
            chat_id=chat_id,
            message_id=mid,
            reply_markup=kb,
        )
        return True
    except TelegramBadRequest as exc:
        if _list_edit_benign(exc):
            return True
        try:
            await bot.edit_message_reply_markup(
                chat_id=chat_id,
                message_id=mid,
                reply_markup=kb,
            )
            await bot.edit_message_text(
                text,
                chat_id=chat_id,
                message_id=mid,
            )
            return True
        except TelegramBadRequest as exc2:
            if _list_edit_benign(exc2):
                return True
            log.debug("list edit step markup failed mid=%s: %s", mid, exc2.message)
        try:
            await bot.edit_message_text(
                text,
                chat_id=chat_id,
                message_id=mid,
                reply_markup=None,
            )
            await bot.edit_message_text(
                text,
                chat_id=chat_id,
                message_id=mid,
                reply_markup=kb,
            )
            return True
        except TelegramBadRequest as exc3:
            if _list_edit_benign(exc3):
                return True
            log.debug("list edit retry failed mid=%s: %s", mid, exc3.message)
        return False


async def send_customer_apps_list(
    bot: Bot,
    chat_id: int,
    uid: int,
    mode: str,
    page: int = 0,
) -> None:
    """Новая плашка списка внизу чата (после меню / смены роли)."""
    await purge_other_list_plaques(bot, chat_id, uid, keep=None)
    text, _, _, _, _, kb = await _list_payload(uid, mode, page)
    sent = await bot.send_message(chat_id, text, reply_markup=kb)
    store.set_customer_apps_list_mid(uid, sent.message_id)


async def navigate_customer_apps_list(
    bot: Bot,
    chat_id: int,
    uid: int,
    mode: str,
    page: int,
    *,
    clicked_message_id: int,
) -> None:
    """Одна плашка списка: правим якорь; чужая (старая) плашка с кнопки — удаляем."""
    text, _, _, _, _, kb = await _list_payload(uid, mode, page)
    clicked = int(clicked_message_id)
    anchor = store.get_customer_apps_list_mid(uid)
    edit_mid = clicked

    if anchor and int(anchor) != clicked:
        await _delete_list_message(bot, chat_id, clicked)
        edit_mid = int(anchor)
    else:
        store.note_customer_apps_list_extra(uid, clicked)

    await purge_other_list_plaques(bot, chat_id, uid, keep=edit_mid)

    if await edit_customer_apps_list(bot, chat_id, edit_mid, uid, mode, page):
        store.retain_customer_apps_list_mid(uid, edit_mid)
        return

    await _delete_list_message(bot, chat_id, edit_mid)
    store.clear_customer_apps_list_mid(uid)
    sent = await bot.send_message(chat_id, text, reply_markup=kb)
    store.set_customer_apps_list_mid(uid, sent.message_id)


async def show_customer_apps_list(
    target: Message,
    uid: int,
    mode: str,
    page: int = 0,
    *,
    prefer_edit: bool = False,
) -> None:
    bot = target.bot
    if not bot:
        return
    chat_id = target.chat.id
    clicked_mid = int(target.message_id)

    if prefer_edit:
        await navigate_customer_apps_list(
            bot,
            chat_id,
            uid,
            mode,
            page,
            clicked_message_id=clicked_mid,
        )
        return

    anchor = store.get_customer_apps_list_mid(uid)
    if anchor and anchor != clicked_mid:
        if await edit_customer_apps_list(bot, chat_id, anchor, uid, mode, page):
            store.retain_customer_apps_list_mid(uid, anchor)
            return
        await _delete_list_message(bot, chat_id, anchor)
        store.clear_customer_apps_list_mid(uid)

    text, _, _, _, _, kb = await _list_payload(uid, mode, page)
    sent = await target.answer(text, reply_markup=kb)
    store.set_customer_apps_list_mid(uid, sent.message_id)


def parse_list_callback(data: str) -> tuple[str, int] | None:
    parts = data.split(":")
    if len(parts) < 3 or parts[0] != "cust" or parts[1] != "list":
        return None
    mode = parts[2]
    if mode in ("archive", "closed"):
        return None
    if mode not in ("active", "unread"):
        return None
    page = 0
    if len(parts) >= 4:
        try:
            page = int(parts[3])
        except ValueError:
            page = 0
    elif mode in ("active", "closed") and len(parts) == 3:
        page = 0
    return mode, page
