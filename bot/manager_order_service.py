"""Manager order operations shared by HTTP routes and workspace commands."""
import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from bot.bot_client import with_bot
from bot.domain_models import OrderDraft

logger = logging.getLogger(__name__)


def actionable_order(st, order_id: str, manager_id: int) -> OrderDraft:
    order = st.orders.get(order_id)
    if order is None:
        order = st.find_order_by_id_prefix(order_id[:8])
    if order is None:
        raise HTTPException(404, "Заказ не найден")
    allowed, tip = st.manager_may_act_on_order(order.id, manager_id)
    if not allowed:
        raise HTTPException(403, tip)
    return order


async def resume_order_executor(st, order_id: str, manager_id: int) -> dict:
    order = actionable_order(st, order_id, manager_id)
    updated, error = st.resume_executor(order.id, manager_id)
    if not updated:
        raise HTTPException(409, error or "Действие недоступно")
    try:
        from bot.executor_difficulty import notify_difficulties
        await with_bot(notify_difficulties)
    except Exception:
        logger.exception("Failed to notify executor about resumed order %s", order.id)
    return {"ok": True}


async def acknowledge_executor_acceptance(st, order_id: str, manager_id: int) -> dict:
    order = actionable_order(st, order_id, manager_id)
    order.executor_acceptance_seen = True
    st.save()
    return {"ok": True}


async def set_order_deadline(st, order_id: str, manager_id: int, deadline_at: str | None) -> dict:
    order = actionable_order(st, order_id, manager_id)
    if order.status in st._TERMINAL_ORDER_STATUSES:
        raise HTTPException(409, "Заказ закрыт")
    value = None
    if deadline_at:
        try:
            parsed = datetime.fromisoformat(deadline_at.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                raise ValueError("timezone required")
            value = parsed.astimezone(timezone.utc).isoformat()
        except ValueError:
            raise HTTPException(400, "Укажите дату и время с часовым поясом")
    order.deadline_at = value
    order.reminder_flags.pop("deadline_soon", None)
    order.reminder_flags.pop("deadline_overdue", None)
    st.save()
    notified = False
    if order.executor_telegram_id:
        label = "не установлен"
        if value:
            deadline = datetime.fromisoformat(value).astimezone(ZoneInfo("Europe/Moscow"))
            label = deadline.strftime("%d.%m.%Y %H:%M МСК")
        try:
            async def notify(bot):
                await bot.send_message(order.executor_telegram_id, f"📅 Срок заказа <code>{order.id[:8]}</code>: {label}.")
            await with_bot(notify)
            notified = True
        except Exception:
            logger.exception("Failed to notify executor about deadline for order %s", order.id)
    return {"deadline_at": value, "executor_notified": notified}
