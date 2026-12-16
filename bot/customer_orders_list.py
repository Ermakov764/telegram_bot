"""Список заказов заказчика: активные / закрытые (архив), по 10 на страницу."""

from __future__ import annotations

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot import customer_list_access
from bot.customer_apps_list import (
    purge_other_list_plaques,
    _delete_list_message,
    _list_edit_benign,
)
from bot.keyboards import customer_order_list_label
from bot.storage import store

ORDERS_PER_PAGE = 10


async def _orders_for_mode(uid: int, mode: str) -> list:
    if mode in ("archive", "closed"):
        return await customer_list_access.list_archive_orders(uid)
    return await customer_list_access.list_active_orders(uid)


def _sorted_orders(orders: list) -> list:
    return sorted(orders, key=lambda x: x.created_at, reverse=True)


async def customer_orders_list_text(uid: int, mode: str, page: int, orders: list) -> tuple[str, int, int, int]:
    orders = _sorted_orders(orders)
    total = len(orders)
    if not total:
        title = (
            "<b>Закрытые заказы</b>"
            if mode in ("archive", "closed")
            else "<b>Активные заказы</b>"
        )
        empty = (
            "Нет закрытых заказов."
            if mode in ("archive", "closed")
            else "Нет активных. Появятся после подтверждения оплаты по заявке."
        )
        return f"{title}\n{empty}", 0, 1, 0
    pages = max(1, (total + ORDERS_PER_PAGE - 1) // ORDERS_PER_PAGE)
    page = max(0, min(page, pages - 1))
    title = (
        "<b>Закрытые заказы</b>"
        if mode in ("archive", "closed")
        else "<b>Активные заказы</b>"
    )
    lines = [
        title,
        "История переписки — в карточке заказа (по связанной заявке).",
    ]
    if mode in ("archive", "closed"):
        lines.append("<i>Здесь только завершённые и отменённые заказы.</i>")
    lines.append(
        f"<i>Стр. {page + 1}/{pages} · заказов: {total} · до {ORDERS_PER_PAGE} на экран</i>"
    )
    lines.append("Выберите:")
    return "\n".join(lines), page, pages, total


def customer_orders_list_kb(
    mode: str,
    orders: list,
    *,
    page: int,
    pages: int,
) -> InlineKeyboardMarkup:
    sorted_orders = _sorted_orders(orders)
    start = page * ORDERS_PER_PAGE
    chunk = sorted_orders[start : start + ORDERS_PER_PAGE]
    active_lbl = "✓ Активные" if mode == "active" else "Активные"
    closed_lbl = (
        "✓ Закрытые" if mode in ("archive", "closed") else "Закрытые"
    )
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text=active_lbl,
                callback_data="cust:olist:active:0",
            ),
            InlineKeyboardButton(
                text=closed_lbl,
                callback_data="cust:olist:closed:0",
            ),
        ],
    ]
    for order in chunk:
        rows.append(
            [
                InlineKeyboardButton(
                    text=customer_order_list_label(order),
                    callback_data=f"cust:orderopen:{order.id[:8]}",
                )
            ]
        )
    nav: list[InlineKeyboardButton] = []
    if page > 0:
        nav.append(
            InlineKeyboardButton(
                text="Назад",
                callback_data=f"cust:olist:{mode}:{page - 1}",
            )
        )
    if page < pages - 1:
        nav.append(
            InlineKeyboardButton(
                text="Вперёд",
                callback_data=f"cust:olist:{mode}:{page + 1}",
            )
        )
    if nav:
        rows.append(nav)
    rows.append(
        [InlineKeyboardButton(text="← Мои заявки", callback_data="cust:list:active:0")]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _list_payload(
    uid: int, mode: str, page: int
) -> tuple[str, int, int, int, list, InlineKeyboardMarkup]:
    orders = await _orders_for_mode(uid, mode)
    text, page, pages, total = await customer_orders_list_text(uid, mode, page, orders)
    kb = customer_orders_list_kb(mode, orders, page=page, pages=pages)
    return text, page, pages, total, orders, kb


async def navigate_customer_orders_list(
    bot: Bot,
    chat_id: int,
    uid: int,
    mode: str,
    page: int,
    *,
    clicked_message_id: int,
) -> None:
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

    try:
        await bot.edit_message_text(
            text,
            chat_id=chat_id,
            message_id=edit_mid,
            reply_markup=kb,
        )
        store.retain_customer_apps_list_mid(uid, edit_mid)
        return
    except Exception as exc:
        from aiogram.exceptions import TelegramBadRequest

        if isinstance(exc, TelegramBadRequest) and _list_edit_benign(exc):
            store.retain_customer_apps_list_mid(uid, edit_mid)
            return

    await _delete_list_message(bot, chat_id, edit_mid)
    store.clear_customer_apps_list_mid(uid)
    sent = await bot.send_message(chat_id, text, reply_markup=kb)
    store.set_customer_apps_list_mid(uid, sent.message_id)


async def send_customer_orders_list(
    bot: Bot,
    chat_id: int,
    uid: int,
    mode: str,
    page: int = 0,
) -> None:
    await purge_other_list_plaques(bot, chat_id, uid, keep=None)
    text, _, _, _, _, kb = await _list_payload(uid, mode, page)
    sent = await bot.send_message(chat_id, text, reply_markup=kb)
    store.set_customer_apps_list_mid(uid, sent.message_id)


async def show_customer_orders_list(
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
        await navigate_customer_orders_list(
            bot,
            chat_id,
            uid,
            mode,
            page,
            clicked_message_id=clicked_mid,
        )
        return

    text, _, _, _, _, kb = await _list_payload(uid, mode, page)
    sent = await target.answer(text, reply_markup=kb)
    store.set_customer_apps_list_mid(uid, sent.message_id)


def parse_orders_list_callback(data: str) -> tuple[str, int] | None:
    parts = data.split(":")
    if len(parts) < 3 or parts[0] != "cust" or parts[1] != "olist":
        return None
    mode = parts[2]
    if mode == "archive":
        mode = "closed"
    if mode not in ("active", "closed"):
        return None
    page = 0
    if len(parts) >= 4:
        try:
            page = int(parts[3])
        except ValueError:
            page = 0
    return mode, page