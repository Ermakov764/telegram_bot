"""Payout ledger mutations and settlement rules shared by bot and HTTP adapters."""
from __future__ import annotations

from typing import Any

from bot.domain_models import OrderDraft, utc_now_iso

_ADMINISTRATION_ROLES = frozenset({"administrator", "superuser"})


def ensure_statement(payout: dict) -> dict:
    from services.crm.modules.finance.ledger import new_statement

    statement = payout.get("statement")
    if not isinstance(statement, dict):
        statement = new_statement(int(payout.get("amount_kopecks") or 0))
        payout["statement"] = statement
    return statement


def payout_for_order(st, order_id: str, payout_id: str | None = None) -> dict[str, Any] | None:
    rows = [p for p in st.executor_payouts if p.get("order_id") == order_id]
    if payout_id:
        return next((p for p in rows if str(p.get("id")) == payout_id), None)
    return next((p for p in rows if p.get("status") != "paid"), rows[-1] if rows else None)


def payout_statement(st, order_id: str, payout_id: str | None = None) -> dict[str, Any] | None:
    payout = payout_for_order(st, order_id, payout_id)
    if not payout:
        return None
    from services.crm.modules.finance.ledger import to_payload

    statement = ensure_statement(payout)
    payload = to_payload(statement)
    payout["statement_payload"] = payload
    return payload


def add_payout_adjustment(
    st,
    order_id: str,
    kind: str,
    amount_kopecks: int,
    reason: str,
    *,
    actor_id: int | str,
    actor_role: str,
    payout_id: str | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    payout = payout_for_order(st, order_id, payout_id)
    if not payout:
        return None, "Выплата не найдена"
    from bot.audit import record_audit
    from services.crm.modules.finance.ledger import add_component, set_status, to_payload

    statement = ensure_statement(payout)
    if statement.get("status") == "paid":
        return None, "Выплаченная ведомость изменяется только корректирующей операцией"
    if not reason.strip():
        return None, "Укажите основание"
    try:
        add_component(statement, kind, int(amount_kopecks), reason.strip())
    except ValueError as exc:
        return None, str(exc)
    statement.setdefault("adjustments", [])
    if kind == "adjustment":
        statement["adjustments"][-1]["actor_id"] = str(actor_id)
        statement["adjustments"][-1]["actor_role"] = actor_role
    if statement.get("status") in {"calculated", "pending_manager_review"}:
        set_status(statement, "pending_manager_review", actor_id=actor_id, reason=reason)
    payout["amount_kopecks"] = int(statement.get("total_kopecks") or 0)
    payout["statement_payload"] = to_payload(statement)
    record_audit(
        st, action="payout.adjusted", entity_type="payout", entity_id=str(payout.get("id")),
        actor_id=actor_id, actor_role=actor_role,
        new_value={"kind": kind, "amount_kopecks": amount_kopecks,
                   "total_kopecks": payout["amount_kopecks"]},
        reason=reason, source="manager_panel",
    )
    st.save()
    return payout["statement_payload"], None


def set_payout_statement_status(
    st,
    order_id: str,
    status: str,
    *,
    actor_id: int | str,
    actor_role: str,
    reason: str = "",
    payout_id: str | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    payout = payout_for_order(st, order_id, payout_id)
    if not payout:
        return None, "Выплата не найдена"
    from bot.audit import record_audit
    from services.crm.modules.finance.ledger import set_status, to_payload

    statement = ensure_statement(payout)
    if statement.get("status") == "paid" and status != "paid":
        return None, "Выплаченная ведомость не изменяется задним числом"
    try:
        set_status(statement, status, actor_id=actor_id, reason=reason)
    except ValueError as exc:
        return None, str(exc)
    payout["statement_payload"] = to_payload(statement)
    record_audit(
        st, action=f"payout.{status}", entity_type="payout",
        entity_id=str(payout.get("id")), actor_id=actor_id, actor_role=actor_role,
        new_value={"status": status}, reason=reason, source="manager_panel",
    )
    st.save()
    return payout["statement_payload"], None


def complete_executor_payout(
    st,
    order_id: str,
    manager_id: int,
    *,
    payout_id: str | None = None,
    actor_role: str = "manager",
) -> tuple[OrderDraft | None, str | None]:
    order = st.orders.get(order_id)
    payout = next((
        item for item in st.executor_payouts
        if item.get("order_id") == order_id
        and (item["id"] == payout_id if payout_id else item.get("status") != "paid")
    ), None)
    allowed = actor_role in _ADMINISTRATION_ROLES
    if not allowed:
        allowed, _ = st.manager_may_act_on_order(order_id, manager_id)
    if not order or not allowed or not payout or (order.status != "payout_pending" and "stage" not in payout):
        return None, "Выплата недоступна"
    if any(d.get("status") == "open" for d in order.disputes):
        return None, "По заказу открыт спор: выплата приостановлена."
    if payout.get("status") != "requisites_confirmed" or not payout.get("receipt"):
        return None, "Нужны подтверждённые реквизиты и чек перевода"
    payout.update(status="paid", paid_at=utc_now_iso(), paid_by=manager_id, receipt_pending=True)
    from services.crm.modules.finance.ledger import set_status, to_payload

    statement = ensure_statement(payout)
    set_status(statement, "paid", actor_id=manager_id, reason="Выплата проведена")
    payout["statement_payload"] = to_payload(statement)
    app = st.applications.get(order.application_id)
    if "stage" in payout and app:
        app.payment_stages[payout["stage"]]["paid_executor_at"] = utc_now_iso()
        all_accepted = all(stage.get("status") == "accepted" for stage in app.payment_stages)
        all_paid = all(stage.get("paid_executor_at") for stage in app.payment_stages)
        if not all_accepted or not all_paid:
            st.save()
            return order, None
    from bot.audit import record_status_change

    previous_status = order.status
    order.status = "closed"
    record_status_change(st, entity_type="order", entity_id=order.id,
                         old_status=previous_status, new_status="closed", actor_id=manager_id,
                         actor_role=actor_role, reason="Завершён расчёт с исполнителем")
    st.cancel_tasks_for_entity(order_id)
    app = st.applications.get(order.application_id)
    if app and app.status not in st._TERMINAL_APP_STATUSES:
        app.status = "closed"
        st.cancel_tasks_for_entity(app.id)
    st.save()
    return order, None


def send_manager_message(st, order, uid, text):
    row = st.add_executor_message(order.id, 'executor', uid, text=text)
    if order.executor_telegram_id != uid:
        # A previous executor's payout correspondence stays out of the new assignment.
        row['assignment_version'] = -1
        st.save()
    return row



def record_executor_feedback(st, payout, order, uid: int, action: str, text: str = '') -> None:
    if action not in {'received', 'missing'}:
        raise ValueError('Неизвестное действие')
    if payout.get('status') != 'paid':
        raise ValueError('Подтверждение доступно после перевода.')
    now = utc_now_iso()
    if action == 'received':
        if not payout.get('received_at'):
            payout['received_at'] = now
            send_manager_message(st, order, uid,
                text=f'Подтверждаю получение выплаты {payout["id"][:8]} — {(payout.get("amount_kopecks") or 0) / 100:g} ₽.')
    elif action == 'missing':
        if payout.get('received_at'):
            raise ValueError('Получение этой выплаты уже подтверждено.')
        if not payout.get('receipt_issue_at'):
            payout['receipt_issue_at'] = now
            send_manager_message(st, order, uid,
                text=f'Деньги по выплате {payout["id"][:8]} не поступили. Сумма {(payout.get("amount_kopecks") or 0) / 100:g} ₽.\n{text.strip()}')
    st.save()
