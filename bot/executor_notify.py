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
    rows = store.executor_unread_messages(executor_id)
    groups: dict[str, list[dict]] = {}
    attempted = False
    for row in rows:
        groups.setdefault(row["order_id"], []).append(row)
    for order_id, messages in groups.items():
        if not any(not r.get("executor_notified") for r in messages):
            continue
        attempted = True
        order = store.orders.get(order_id)
        if not order or order.executor_telegram_id != executor_id:
            continue
        last = messages[-1]
        preview = (last.get("text") or ("📎 Вложение" if last.get("attachment") else ""))[:160]
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="📜 Переписка", callback_data=f"exec:hist:{order_id}:0"), InlineKeyboardButton(text="📂 Открыть заказ", callback_data=f"exec:order:{order_id}")]])
        title = f"{len(messages)} новых сообщений" if len(messages) > 1 else "Новое сообщение от менеджера"
        text = f"📬 <b>{title}</b>\nЗаказ <code>{order_id[:8]}</code>\n{escape_html(order.work_type_name)} — {escape_html(order.topic[:90])}\n\n{escape_html(preview)}"
        try:
            sent = None
            if order.executor_notice_message_id:
                try:
                    await bot.edit_message_text(text, chat_id=executor_id, message_id=order.executor_notice_message_id, reply_markup=kb)
                except Exception:
                    order.executor_notice_message_id = None
            if not order.executor_notice_message_id:
                sent = await bot.send_message(executor_id, text, reply_markup=kb)
                order.executor_notice_message_id = getattr(sent, "message_id", None)
        except Exception:
            log.exception("Executor message notification failed")
            continue
        for row in messages:
            row["executor_notified"] = True
        if order.executor_notice_message_id:
            messages[-1]["notification_message_id"] = order.executor_notice_message_id
        store.save()
    if attempted:
        await refresh_executor_menu(bot, executor_id)


_manager_notification_lock = None


async def retry_manager_notifications(bot: Bot, *, data_store=None) -> None:
    """Повторяет сохранённые уведомления; сообщения уже доступны в панели."""
    import asyncio
    global _manager_notification_lock
    data_store = data_store or store
    if _manager_notification_lock is None:
        _manager_notification_lock = asyncio.Lock()
    async with _manager_notification_lock:
        groups = {}
        for row in data_store.executor_messages:
            for manager_id in row.get("manager_notification_pending", []):
                groups.setdefault((row.get("order_id"), manager_id), []).append(row)
        for (order_id, manager_id), rows in groups.items():
            if not order_id:
                continue
            try:
                await bot.send_message(manager_id, f"💬 Новое сообщение исполнителя по заказу <code>{escape_html(order_id[:8])}</code>. Откройте чат исполнителя в панели.")
            except Exception:
                log.warning("Manager notification failed for order %s", order_id, exc_info=True)
                continue
            for row in rows:
                row["manager_notification_pending"] = [x for x in row.get("manager_notification_pending", []) if x != manager_id]
            data_store.save()


async def notification_retry_loop(bot: Bot) -> None:
    import asyncio
    while True:
        try:
            await retry_manager_notifications(bot)
            executor_ids = {o.executor_telegram_id for o in store.orders.values() if o.executor_telegram_id}
            for executor_id in executor_ids:
                await notify_executor_messages(bot, executor_id)
        except Exception:
            log.exception("Notification retry loop failed")
        await asyncio.sleep(60)
