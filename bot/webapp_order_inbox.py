"""Очередь заказов и подсказки для Mini App менеджера."""

from __future__ import annotations

from bot.storage import OrderDraft, store

ORDER_ATTENTION_LABEL = {
    "quality": "Проверить работу",
    "in_progress": "Контроль выполнения",
    "awaiting_executor": "Запустить в работу",
}


def order_action_hint(
    order: OrderDraft, *, manager_telegram_id: int, can_act: bool
) -> str:
    if order.status == "quality_review" and can_act:
        return ORDER_ATTENTION_LABEL["quality"]
    if order.status == "awaiting_executor" and can_act:
        return "Запустить в работу"
    if order.status == "in_progress" and can_act:
        return "Отправить на проверку"
    if order.status == "delivered" and can_act:
        return "Закрыть заказ"
    if can_act and store.client_messages_for_app(order.application_id):
        return "Ответить клиенту"
    owner = store.order_claimed_by(order.id)
    if owner and owner != manager_telegram_id:
        return f"Ведёт менеджер tg:{owner}"
    return ""


def order_next_action(order: OrderDraft, *, can_act: bool) -> tuple[str | None, str | None]:
    """(action_code, button_label) для следующего шага по заказу."""
    if not can_act:
        return None, None
    if order.status == "awaiting_executor":
        return "start_work", "В работу"
    if order.status == "in_progress":
        return "submit_review", "На проверку"
    if order.status == "quality_review":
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
        if order.status == "quality_review":
            add(order, 95, "quality")
        elif order.status == "awaiting_executor":
            add(order, 80, "awaiting_executor")
        elif order.status == "in_progress":
            add(order, 60, "in_progress")
        elif order.status == "delivered":
            add(order, 50, "in_progress")

    out.sort(key=lambda x: (-x[0], x[1].created_at))
    return out


def manager_attention_orders(
    manager_telegram_id: int,
) -> list[tuple[OrderDraft, str]]:
    return [(o, kind) for _, o, kind in manager_order_attention_entries(manager_telegram_id)]