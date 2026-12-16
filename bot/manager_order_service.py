"""Manager order operations shared by HTTP routes and workspace commands."""
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from services.crm.modules.orders import service as order_service
from bot.api_errors import call_domain

from bot.bot_client import with_bot
from bot.domain_models import OrderDraft

logger = logging.getLogger(__name__)


def actionable_order(st, order_id: str, manager_id: int) -> OrderDraft:
    return call_domain(order_service.actionable_order, st, order_id, manager_id)


async def resume_order_executor(st, order_id: str, manager_id: int) -> dict:
    order = call_domain(order_service.resume_executor, st, order_id, manager_id)
    try:
        from bot.executor_difficulty import notify_difficulties
        await with_bot(notify_difficulties)
    except Exception:
        logger.exception("Failed to notify executor about resumed order %s", order.id)
    return {"ok": True}


async def acknowledge_executor_acceptance(st, order_id: str, manager_id: int) -> dict:
    call_domain(order_service.acknowledge_acceptance, st, order_id, manager_id)
    return {"ok": True}


async def set_order_deadline(st, order_id: str, manager_id: int, deadline_at: str | None) -> dict:
    order = call_domain(order_service.set_deadline, st, order_id, manager_id, deadline_at)
    value = order.deadline_at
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
