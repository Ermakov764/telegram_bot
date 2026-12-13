"""Executor payout presentation shared by Telegram cards and the Mini App."""
from __future__ import annotations

from bot.domain_statuses import TERMINAL_STATUSES

from typing import TYPE_CHECKING

from bot.domain_models import OrderDraft
from bot.identifiers import order_display

if TYPE_CHECKING:
    from bot.storage import MemoryStore

PAYOUT_LABELS = {
    "pending": "Укажите реквизиты",
    "amount_pending": "Сумма уточняется",
    "requisites_review": "Подтвердите реквизиты",
    "requisites_confirmed": "Ожидаем перевод",
    "paid": "Перевод отмечен менеджером",
    "expected": "Ожидается за работу",
}


def payout_row(st: MemoryStore, payout: dict, order: OrderDraft) -> dict:
    stage_index = payout.get("stage")
    app = st.applications.get(order.application_id)
    stage = None
    if isinstance(stage_index, int) and app and 0 <= stage_index < len(app.payment_stages):
        stage = app.payment_stages[stage_index]
    status = payout.get("status", "pending")
    label = PAYOUT_LABELS.get(status, "Ожидаем выплату")
    if payout.get("receipt_issue_at") and not payout.get("received_at"):
        label = "Обращение о непоступлении отправлено"
    if payout.get("received_at"):
        label = "Получение подтверждено"
    stage_name = (stage or {}).get("title")
    if not stage_name:
        stage_name = f"Этап {stage_index + 1}" if stage_index is not None else ""
    return {
        "id": payout["id"],
        "order_id": order.id,
        "number": order_display(order),
        "title": order.topic,
        "stage": stage_index,
        "stage_name": stage_name,
        "amount": payout.get("amount_kopecks"),
        "status": status,
        "label": label,
        "paid_at": payout.get("paid_at"),
        "received_at": payout.get("received_at"),
        "issue_at": payout.get("receipt_issue_at"),
        "requisites": payout.get("requisites", ""),
        "statement": payout.get("statement_payload") or payout.get("statement") or {},
        "has_receipt": status == "paid" and bool((payout.get("receipt") or {}).get("file_id")),
    }


def payments_payload(st: MemoryStore, uid: int) -> dict:
    rows = []
    orders_with_payouts = set()
    stages_by_order = {}
    for payout in st.executor_payouts:
        order_id = payout.get("order_id")
        orders_with_payouts.add(order_id)
        stages_by_order.setdefault(order_id, set()).add(payout.get("stage"))
        order = st.orders.get(order_id)
        if order and payout.get("executor_id", order.executor_telegram_id) == uid:
            rows.append(payout_row(st, payout, order))
    for order in st.orders.values():
        if order.executor_telegram_id != uid or order.status in TERMINAL_STATUSES:
            continue
        app = st.applications.get(order.application_id)
        if app and app.payment_stages and app.manager_panel.get("settlement_per_stage"):
            existing_stages = stages_by_order.get(order.id, set())
            for index, stage in enumerate(app.payment_stages):
                if (stage.get("executor_id") or uid) != uid or stage.get("paid_executor_at"):
                    continue
                if index in existing_stages:
                    continue
                expected = {
                    "id": f"expected-{order.id}-{index}",
                    "stage": index,
                    "status": "expected",
                    "amount_kopecks": stage.get("executor_fee_kopecks"),
                }
                rows.append(payout_row(st, expected, order))
        elif order.id not in orders_with_payouts:
            expected = {
                "id": f"expected-{order.id}",
                "status": "expected",
                "amount_kopecks": order.executor_payout_kopecks,
            }
            rows.append(payout_row(st, expected, order))
    totals = {"expected": 0, "pending": 0, "paid": 0}
    for row in rows:
        category = row["status"] if row["status"] in {"expected", "paid"} else "pending"
        totals[category] += row["amount"] or 0
    rows.sort(key=lambda row: (
        row["status"] == "paid",
        row["number"],
        row["stage"] if row["stage"] is not None else -1,
    ))
    return {"totals": totals, "payouts": rows}
