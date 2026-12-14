"""Очередь заказов и подсказки для Mini App менеджера."""

from __future__ import annotations

from bot.storage import OrderDraft, store
from bot.config import settings
from bot.domain_statuses import OrderStatus

ORDER_ATTENTION_LABEL = {
    "quality": "Проверить работу",
    "in_progress": "Контроль выполнения",
    "executor_message": "Сообщение исполнителя",
    "executor_accepted": "Исполнитель принял заказ",
    "payout": "Выплата исполнителю",
    "dispute": "Спор заказчика",
}


def order_action_hint(
    order: OrderDraft, *, manager_telegram_id: int, can_act: bool
) -> str:
    if can_act and any(d.get("status") == "open" for d in order.disputes):
        return "Открыт спор заказчика — требуется решение"
    if can_act and order.status == OrderStatus.REASSIGNMENT_PENDING:
        return "Исполнитель не может выполнить — требуется переназначение"
    if order.status == OrderStatus.AWAITING_EXECUTOR and can_act:
        eligible = any(o.get("order_id") == order.id and o.get("status") == "pending" and (settings.allow_self_assignment or o.get("executor_telegram_id") not in (order.customer_telegram_id, order.manager_telegram_id)) for o in store.executor_offers)
        return "Ожидается ответ исполнителя" if eligible else "Нет доступных исполнителей для этого заказа"
    if order.status == OrderStatus.AWAITING_STAGE_PAYMENT and can_act:
        return "Ожидается оплата следующей части. Чек появится в разделе заявок."
    if order.status == OrderStatus.AWAITING_FINAL_PAYMENT and can_act:
        return "Работа принята. Ожидается финальный платёж заказчика."
    if order.status == OrderStatus.REVISION and can_act:
        return "Работа на доработке у исполнителя"
    if order.status == OrderStatus.QUALITY_REVIEW and can_act:
        return ORDER_ATTENTION_LABEL["quality"]
    if order.status == OrderStatus.IN_PROGRESS and can_act:
        if order.review_requested_at:
            return "Заказчик запросил правки — уточните детали и сообщите исполнителю"
        return "Ожидается работа исполнителя" if order.executor_telegram_id else "Отправить на проверку"
    if order.status == OrderStatus.DELIVERED and can_act:
        app = store.applications.get(order.application_id)
        if app and app.payment_stages:
            return "Ожидается приёмка части заказчиком"
        return "Ожидается приёмка заказчика или окончание срока правок"
    if order.status == OrderStatus.PAYOUT_PENDING and can_act:
        return "Совершить оплату исполнителю — откройте уведомление бота"
    if order.status == OrderStatus.QUALITY_ACCEPTED and can_act:
        return "Передать работу клиенту"
    if can_act and store.client_messages_for_app(order.application_id):
        return "Ответить клиенту"
    owner = store.order_claimed_by(order.id)
    if owner and owner != manager_telegram_id:
        return f"Ведёт менеджер tg:{owner}"
    return ""


def order_next_action(order: OrderDraft, *, can_act: bool) -> tuple[str | None, str | None]:
    """(action_code, button_label) — только ручные шаги менеджера после автоподбора."""
    if not can_act:
        return None, None
    if order.status == OrderStatus.QUALITY_ACCEPTED:
        return "deliver_accepted", "Запросить приёмку заказчика"
    if order.executor_telegram_id and (order.status == OrderStatus.IN_PROGRESS or store.submissions_for_order(order.id)):
        return None, None
    if order.status == OrderStatus.IN_PROGRESS:
        return "submit_review", "На проверку"
    if order.status == OrderStatus.QUALITY_REVIEW:
        return "accept_quality", "Выдать клиенту"
    return None, None


def manager_order_attention_entries(
    manager_telegram_id: int,
) -> list[tuple[int, OrderDraft, str]]:
    out: list[tuple[int, OrderDraft, str]] = []
    seen: set[str] = set()

    def add(order: OrderDraft, priority: int, kind: str) -> None:
        if order.id in seen:
            return
        seen.add(order.id)
        out.append((priority, order, kind))

    for order in store.manager_in_progress_orders(manager_telegram_id):
        if any(d.get("status") == "open" for d in order.disputes):
            add(order, 150, "dispute")
        elif order.status == OrderStatus.REASSIGNMENT_PENDING:
            add(order, 145, "in_progress")
        elif order.status == OrderStatus.PAYOUT_PENDING:
            add(order, 115, "payout")
        elif order.executor_accepted_at and not order.executor_acceptance_seen:
            add(order, 120, "executor_accepted")
        elif any(m.get("sender") == "executor" and not m.get("manager_read") for m in store.executor_conversation(order.id)):
            add(order, 110, "executor_message")
        elif order.status == OrderStatus.QUALITY_REVIEW:
            add(order, 95, "quality")
        elif order.status == OrderStatus.REVISION:
            add(order, 70, "in_progress")
        elif order.status == OrderStatus.AWAITING_FINAL_PAYMENT:
            add(order, 80, "in_progress")
        elif order.status == OrderStatus.IN_PROGRESS:
            add(order, 100 if order.review_requested_at else 60, "in_progress")
        elif order.status in (OrderStatus.DELIVERED, OrderStatus.QUALITY_ACCEPTED):
            add(order, 50, "in_progress")

    out.sort(key=lambda x: (-x[0], x[1].created_at))
    return out


def manager_attention_orders(
    manager_telegram_id: int,
) -> list[tuple[OrderDraft, str]]:
    return [(o, kind) for _, o, kind in manager_order_attention_entries(manager_telegram_id)]
