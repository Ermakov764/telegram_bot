"""Напоминания для назначенных заказов; отметки сохраняются после доставки."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from aiogram import Bot
from bot.storage import MemoryStore, store

log = logging.getLogger(__name__)


def due_order_reminders(st: MemoryStore, now: datetime) -> list[tuple[str, int, str, str, str]]:
    due = []
    for order in st.orders.values():
        if order.status in st._TERMINAL_ORDER_STATUSES:
            continue
        if order.deadline_at and order.status == "in_progress":
            try:
                deadline = datetime.fromisoformat(order.deadline_at)
                if deadline.tzinfo is None:
                    continue
                if now >= deadline and order.manager_telegram_id:
                    due.append((order.id, order.manager_telegram_id, "deadline_overdue", order.deadline_at,
                                f"⚠️ Срок заказа <code>{order.id[:8]}</code> истёк. Проверьте выполнение в панели."))
                elif now < deadline <= now + timedelta(hours=24) and order.executor_telegram_id:
                    due.append((order.id, order.executor_telegram_id, "deadline_soon", order.deadline_at,
                                f"⏰ До срока заказа <code>{order.id[:8]}</code> осталось не более 24 часов."))
            except (ValueError, TypeError):
                pass
        if order.status == "quality_review" and order.manager_telegram_id:
            rows = st.submissions_for_order(order.id)
            row = rows[-1] if rows else None
            if row and row.get("status") == "review":
                try:
                    submitted = datetime.fromisoformat(row["submitted_at"])
                    if submitted.tzinfo is not None and now >= submitted + timedelta(hours=24):
                        due.append((order.id, order.manager_telegram_id, "review_wait", row["id"],
                                    f"⏰ Работа по заказу <code>{order.id[:8]}</code> ожидает проверки более суток."))
                except (ValueError, TypeError, KeyError):
                    pass
    return [item for item in due if st.orders[item[0]].reminder_flags.get(item[2]) != item[3]]


async def send_due_reminders(bot: Bot, st: MemoryStore = store, now: datetime | None = None) -> None:
    for order_id, user_id, key, version, text in due_order_reminders(st, now or datetime.now(timezone.utc)):
        order = st.orders.get(order_id)
        role = "executor" if (order and user_id == order.executor_telegram_id) else "manager"
        try:
            await bot.send_message(
                user_id, text,
                application_id=order.application_id if order else None,
                order_id=order_id,
                required_role=role,
                assignment_version=order.assignment_version if (order and role == "executor") else None,
            )
        except Exception:
            log.exception("Reminder delivery failed for order %s", order_id[:8])
            continue
        if order:
            order.reminder_flags[key] = version
            st.save()


async def reminder_loop(telegram_bot: Bot) -> None:
    while True:
        try:
            from bot.crm_unit_of_work import transaction
            from bot.queued_bot import QueuedBot

            async with transaction():
                bot = QueuedBot(telegram_bot)
                await send_due_reminders(bot)
                from bot.lifecycle import run_lifecycle_tick
                await run_lifecycle_tick(bot)
                from bot.customer_acceptance import process_acceptances
                await process_acceptances(bot)
                from bot.customer_disputes import notify_disputes, notify_dispute_resolutions
                await notify_disputes(bot)
                await notify_dispute_resolutions(bot)
                from bot.executor_difficulty import notify_difficulties
                await notify_difficulties(bot)
                from bot.executor_payout import send_receipt, notify_payout_started, notify_requisites_confirmed, notify_requisites_change, payout_active
                for payout in list(store.executor_payouts):
                    order = store.orders.get(payout.get("order_id"))
                    if payout_active(order, payout) and (not payout.get("executor_request_notified") or not payout.get("manager_request_notified")):
                        await notify_payout_started(bot, order, payout)
                    if order and payout.get("manager_change_notice_pending"):
                        await notify_requisites_change(bot, order, payout)
                    if payout_active(order, payout) and payout.get("status") == "requisites_confirmed":
                        await notify_requisites_confirmed(bot, order, payout)
                    if order and payout.get("receipt_pending"):
                        await send_receipt(bot, order, payout)
        except Exception:
            log.exception("Reminder loop failed")
        await asyncio.sleep(300)
