"""Уведомления и счётчики исполнителя, отдельно от чата заказчика."""
from __future__ import annotations

import logging
from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from bot.formatting import escape_html
from bot.menu_kb import main_menu_for_user
from bot.storage import store

log = logging.getLogger(__name__)
# Не заменять клавиатуру выхода во время диалога или сдачи работы.
active_executor_sessions: set[int] = set()


async def refresh_executor_menu(bot: Bot, executor_id: int) -> None:
    if store.get_role(executor_id) != "executor" or executor_id in active_executor_sessions:
        return
    try:
        await bot.send_message(executor_id, "Меню исполнителя", reply_markup=main_menu_for_user(executor_id))
    except Exception:
        log.exception("Executor menu refresh failed")


async def notify_executor_messages(bot: Bot, executor_id: int) -> None:
    if store.get_role(executor_id) != "executor":
        return
    rows = [r for r in store.executor_unread_messages(executor_id) if not r.get("executor_notified")]
    groups: dict[str, list[dict]] = {}
    for row in rows:
        groups.setdefault(row["order_id"], []).append(row)
    for order_id, messages in groups.items():
        order = store.orders.get(order_id)
        if not order or order.executor_telegram_id != executor_id:
            continue
        last = messages[-1]
        preview = (last.get("text") or ("📎 Вложение" if last.get("attachment") else ""))[:160]
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="📜 Открыть переписку", callback_data=f"exec:chat:{order_id}")]])
        try:
            await bot.send_message(executor_id, f"📬 <b>Новое сообщение от менеджера</b>\nЗаказ <code>{order_id[:8]}</code>\n{escape_html(order.work_type_name)} — {escape_html(order.topic[:90])}\n\n{escape_html(preview)}", reply_markup=kb)
        except Exception:
            log.exception("Executor message notification failed")
            continue
        for row in messages:
            row["executor_notified"] = True
        store.save()
    if groups:
        await refresh_executor_menu(bot, executor_id)
