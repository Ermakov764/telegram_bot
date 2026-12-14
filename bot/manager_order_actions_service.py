"""Manager workflow orchestration with explicit store and notification runner."""

from __future__ import annotations
from aiogram import Bot
from bot.manager_presenters import (
    order_item,
)
from bot.webapp_manager_actions import (
    advance_order_step as action_advance_order,
    claim_order as action_claim_order,
    complete_order as action_complete_order,
    refuse_order as action_refuse_order,
)
from bot.domain_errors import DomainError, ErrorCode
from bot import order_service as domain_orders


def _terminal_error(error):
    message = error or "Не удалось изменить статус"
    code = ErrorCode.CONFLICT if "уже завершена" in message.lower() else ErrorCode.BAD_REQUEST
    return DomainError(code, message)


async def reassign_order(store, _with_bot, order_id, user):
    order = domain_orders.actionable_order(store, order_id, user.telegram_id)
    updated, error = store.reassign_executor(order.id, user.telegram_id)
    if not updated:
        raise DomainError(ErrorCode.CONFLICT, error or "Переназначение недоступно")
    from bot.executor_offers import notify_pending_offers
    from bot.executor_difficulty import notify_difficulties

    try:

        async def notify(bot: Bot):
            await notify_difficulties(bot)
            await notify_pending_offers(
                bot,
                [
                    o
                    for o in store.executor_offers
                    if o.get("order_id") == order.id
                    and o.get("status") == "pending"
                    and not o.get("notified_at")
                ],
            )

        await _with_bot(notify)
    except Exception:
        pass
    return {"ok": True}


async def resolve_customer_dispute(store, _with_bot, order_id, dispute_id, body, user):
    order = domain_orders.actionable_order(store, order_id, user.telegram_id)
    dispute = next((d for d in order.disputes if d.get("id") == dispute_id), None)
    if not dispute or dispute.get("status") != "open":
        raise DomainError(ErrorCode.CONFLICT, "Спор уже закрыт или не найден")
    decision = body.decision.strip()
    if len(decision) < 5:
        raise DomainError(ErrorCode.BAD_REQUEST, "Опишите решение")
    from bot.customer_disputes import notify_dispute_resolutions
    from bot.dispute_service import resolve_dispute

    resolve_dispute(store, order, dispute, user.telegram_id, decision)
    try:
        await _with_bot(notify_dispute_resolutions)
    except Exception:
        pass
    return {"ok": True}


async def post_order_claim(store, _with_bot, order_id, user):
    order = store.orders.get(order_id) or store.find_order_by_id_prefix(order_id[:8])
    if not order:
        raise DomainError(ErrorCode.NOT_FOUND, "Заказ не найден")

    async def run(bot: Bot) -> dict:
        ok, err = await action_claim_order(bot, order, manager_id=user.telegram_id)
        if not ok:
            if err == "ORDER_AUTO_ASSIGNED":
                who = store.order_claimed_by(order.id)
                raise DomainError(
                    ErrorCode.BAD_REQUEST,
                    f"Заказ закреплён за менеджером tg:{who}. Общего пула заказов нет.",
                )
            raise DomainError(ErrorCode.BAD_REQUEST, "Заказы не берутся из общего пула")
        fresh = store.orders.get(order.id)
        return {
            "claimed": True,
            "application": order_item(store, fresh or order, manager_telegram_id=user.telegram_id),
        }

    return await _with_bot(run)


async def post_order_advance(store, _with_bot, order_id, body, user):
    order = domain_orders.actionable_order(store, order_id, user.telegram_id)
    if order.executor_telegram_id and body.action.strip() == "submit_review":
        raise DomainError(ErrorCode.CONFLICT, "Исполнитель должен передать работу через бота")
    if store.submissions_for_order(order.id) and body.action.strip() == "accept_quality":
        raise DomainError(ErrorCode.CONFLICT, "Используйте проверку переданной работы")

    async def run(bot: Bot) -> dict:
        ok, err = await action_advance_order(
            bot, order, manager_id=user.telegram_id, action=body.action.strip()
        )
        if not ok:
            raise _terminal_error(err)
        fresh = store.orders.get(order.id)
        return {
            "advanced": True,
            "application": order_item(store, fresh or order, manager_telegram_id=user.telegram_id),
        }

    return await _with_bot(run)


async def post_order_complete(store, _with_bot, order_id, user):
    order = domain_orders.actionable_order(store, order_id, user.telegram_id)

    async def run(bot: Bot) -> dict:
        ok, err = await action_complete_order(bot, order, manager_id=user.telegram_id)
        if not ok:
            raise _terminal_error(err)
        return {"status": "closed", "order_id": order.id}

    return await _with_bot(run)


async def post_order_refuse(store, _with_bot, order_id, user):
    order = domain_orders.actionable_order(store, order_id, user.telegram_id)

    async def run(bot: Bot) -> dict:
        ok, err = await action_refuse_order(bot, order, manager_id=user.telegram_id)
        if not ok:
            raise _terminal_error(err)
        return {"status": "cancelled", "order_id": order.id}

    return await _with_bot(run)


async def review_work_submission(store, _with_bot, order_id, body, user):
    order = domain_orders.executor_chat_order(store, order_id, user.telegram_id, sending=True)
    row, err = store.review_executor_work(order.id, user.telegram_id, body.decision, body.comment)
    if not row:
        raise DomainError(ErrorCode.CONFLICT, err or "Не удалось сохранить решение")
    from bot.executor_notify import retry_work_notifications

    try:

        async def notify(bot: Bot):
            await retry_work_notifications(bot)

        await _with_bot(notify)
    except Exception:
        pass
    return {
        "submission": row,
        "executor_notified": not row.get("executor_review_notice_pending", False),
    }
