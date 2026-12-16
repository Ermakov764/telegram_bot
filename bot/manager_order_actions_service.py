"""Manager workflow orchestration with explicit store and notification runner."""

from __future__ import annotations
from bot.manager_presenters import (
    order_item,
)
from bot.domain_errors import DomainError, ErrorCode
from services.crm.modules.orders import service as domain_orders


async def reassign_order(store, order_id, user):
    order = domain_orders.actionable_order(store, order_id, user.telegram_id)
    updated, error = store.reassign_executor(order.id, user.telegram_id)
    if not updated:
        raise DomainError(ErrorCode.CONFLICT, error or "Переназначение недоступно")
    return {"ok": True}


async def resolve_customer_dispute(store, order_id, dispute_id, body, user):
    order = domain_orders.actionable_order(store, order_id, user.telegram_id)
    dispute = next((d for d in order.disputes if d.get("id") == dispute_id), None)
    if not dispute or dispute.get("status") != "open":
        raise DomainError(ErrorCode.CONFLICT, "Спор уже закрыт или не найден")
    decision = body.decision.strip()
    if len(decision) < 5:
        raise DomainError(ErrorCode.BAD_REQUEST, "Опишите решение")
    from bot.dispute_service import resolve_dispute

    resolve_dispute(store, order, dispute, user.telegram_id, decision)
    return {"ok": True}


async def post_order_claim(store, order_id, user):
    order = store.orders.get(order_id) or store.find_order_by_id_prefix(order_id[:8])
    if not order:
        raise DomainError(ErrorCode.NOT_FOUND, "Заказ не найден")

    ok, err = domain_orders.claim_order(store, order.id, user.telegram_id)
    if not ok:
        if err == "ORDER_AUTO_ASSIGNED":
            who = store.order_claimed_by(order.id)
            raise DomainError(ErrorCode.BAD_REQUEST, f"Заказ закреплён за менеджером tg:{who}. Общего пула заказов нет.")
        raise DomainError(ErrorCode.BAD_REQUEST, "Заказы не берутся из общего пула")
    fresh = store.orders.get(order.id)
    return {
        "claimed": True,
        "application": order_item(store, fresh or order, manager_telegram_id=user.telegram_id),
    }


async def post_order_advance(store, order_id, body, user):
    order = domain_orders.advance_order(store, order_id, user.telegram_id, body.action.strip())
    return {
        "advanced": True,
        "application": order_item(store, order, manager_telegram_id=user.telegram_id),
    }


async def post_order_complete(store, order_id, user):
    order = domain_orders.terminalize_order(store, order_id, user.telegram_id, "closed")
    return {"status": "closed", "order_id": order.id}


async def post_order_refuse(store, order_id, user):
    order = domain_orders.terminalize_order(store, order_id, user.telegram_id, "cancelled")
    return {"status": "cancelled", "order_id": order.id}


async def review_work_submission(store, order_id, body, user):
    order = domain_orders.executor_chat_order(store, order_id, user.telegram_id, sending=True)
    row, err = store.review_executor_work(order.id, user.telegram_id, body.decision, body.comment)
    if not row:
        raise DomainError(ErrorCode.CONFLICT, err or "Не удалось сохранить решение")
    return {
        "submission": row,
        "executor_notified": not row.get("executor_review_notice_pending", False),
    }
