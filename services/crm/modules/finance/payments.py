"""Payment commands shared by HTTP and dialog adapters.

The caller owns the CRM transaction. Notification intent is persisted in that
transaction and rendered by the notification adapter after the command commits.
"""
from bot.crm_outbox import append_manager_outbox
from bot.domain_errors import DomainError, ErrorCode
from services.crm.modules.finance.payment_verify import (
    validate_manager_payment_confirm,
    validate_manager_payment_reject,
)


_MUTATION_ERRORS = {
    "NOT_FOUND": (ErrorCode.NOT_FOUND, "Заявка не найдена"),
    "BAD_STATUS": (ErrorCode.BAD_REQUEST, "Сейчас нельзя выполнить операцию с оплатой"),
    "NO_TASK": (ErrorCode.BAD_REQUEST, "Нет ожидающей проверки оплаты"),
    "NO_RECEIPT": (ErrorCode.BAD_REQUEST, "Клиент не приложил чек"),
}


def _application(st, application_id: str, manager_id: int, *, preauthorized: bool = False):
    app = st.applications.get(application_id)
    if app is None:
        raise DomainError(ErrorCode.NOT_FOUND, "Заявка не найдена")
    if not preauthorized:
        allowed, reason = st.manager_may_act_on_application(app.id, manager_id)
        if not allowed:
            raise DomainError(ErrorCode.FORBIDDEN, reason)
    return app


def _require_updated(updated, error):
    if updated is None:
        code, message = _MUTATION_ERRORS.get(
            error, (ErrorCode.CONFLICT, error or "Операция с оплатой недоступна")
        )
        raise DomainError(code, message)
    return updated


def _notify(st, app, *, outcome: str, manager_id: int, text: str):
    order = st.order_for_application(app.id)
    append_manager_outbox(
        app, kind="payment_decision", recipient=app.customer_telegram_id,
        manager_id=manager_id, outcome=outcome, text=text,
        application_number=app.customer_number or app.id[:8], topic=app.topic or "Работа",
        amount_due=app.amount_due(), order_created=bool(order),
        awaiting_payment=app.status == "awaiting_payment",
    )
    st.save()


def repeat_payment_thread_line(app, *, reject_note: str) -> str | None:
    """Повторная форма оплаты после отклонения чека; None — не хватает суммы/реквизитов."""
    price = app.amount_due()
    req = (app.payment_requisites or "").strip()
    if price is None or price <= 0 or not req:
        return None
    note = (reject_note or app.payment_reject_note or "").strip()
    lead = f"Оплата не подтверждена. {note}\n\n" if note else "Оплата не подтверждена.\n\n"
    return (
        f"{lead}"
        f"Повторная форма оплаты: {price} ₽.\n"
        f"Реквизиты:\n{req}\n"
        "Оплата — экран «Оплатить» в боте."
    )


def confirm_payment(st, application_id: str, manager_id: int, payload: dict, *,
                    actor_id: int | None = None, payment_index: int | None = None,
                    actor_role: str = "manager", source: str = "manager_panel",
                    preauthorized: bool = False):
    app = _application(st, application_id, manager_id, preauthorized=preauthorized)
    amount = validate_manager_payment_confirm(app, payload)
    updated, error = st.confirm_payment(
        app.id, actual_amount=amount, manager_id=manager_id,
        actor_id=actor_id or manager_id,
        manager_comment=str(payload.get("managerComment") or ""),
        payment_index=payment_index, actor_role=actor_role, source=source,
    )
    app = _require_updated(updated, error)
    line = "Оплата подтверждена — заявка в работе."
    if app.status == "awaiting_payment":
        line = f"Поступление зафиксировано частично. Осталось доплатить {app.amount_due()} ₽."
    st.log_manager_out(
        app.id, f"Менеджер: {line}", customer_telegram_id=app.customer_telegram_id,
        manager_telegram_id=manager_id, kind="payment_ok",
    )
    st.push_customer_message(app.customer_telegram_id, line, kind="message", application_id=app.id)
    _notify(st, app, outcome="confirmed", manager_id=manager_id, text=line)
    return app


def reject_payment(st, application_id: str, manager_id: int, payload: dict, *,
                   payment_index: int | None = None, actor_role: str = "manager",
                   source: str = "manager_panel", preauthorized: bool = False):
    app = _application(st, application_id, manager_id, preauthorized=preauthorized)
    reason = validate_manager_payment_reject(app, payload)
    updated, error = st.reject_payment(
        app.id, manager_id=manager_id, note=reason,
        payment_index=payment_index, actor_role=actor_role, source=source,
    )
    app = _require_updated(updated, error)
    line = repeat_payment_thread_line(app, reject_note=reason)
    if line:
        st.log_manager_out(
            app.id, line.strip(), customer_telegram_id=app.customer_telegram_id,
            manager_telegram_id=manager_id, kind="quote",
        )
        st.push_customer_message(app.customer_telegram_id, line.strip(), kind="quote", application_id=app.id)
    _notify(st, app, outcome="rejected", manager_id=manager_id, text=reason)
    return app
