"""Очередь менеджера (прототип work_tasks из §6.6, без PostgreSQL)."""

from __future__ import annotations

TASK_LABEL = {
    "quote": "цена",
    "payment_verify": "оплата",
    "payment_reported": "оплата",
    "customer_message": "сообщение",
    "quality": "качество",
    "assignment_sla": "исполнитель",
    "matching": "подбор",
    "order_message": "сообщение",
    "cancel_request": "отмена",
    "refund": "возврат",
}

OPEN_STATUSES = frozenset({"queued", "claimed"})