"""Application commands independent of message and HTTP representations."""
from bot.crm_outbox import append_manager_outbox
from bot.domain_errors import DomainError, ErrorCode


def terminal_notice(st, app):
    messages = {
        "closed": "Заявка выполнена и закрыта. Новый заказ — «Новая заявка».",
        "cancelled": "Заявка отменена менеджером. Можно оформить новую.",
    }
    if app.status not in messages:
        return
    text = f"Заявка {app.customer_number or app.id[:8]} · {app.topic}\n{messages[app.status]}"
    append_manager_outbox(app, kind="application_terminal", recipient=app.customer_telegram_id, text=text)
    st.save()


def claim_application(st, application_id: str, manager_id: int):
    if st.application_claimed_by(application_id) == manager_id:
        return True, None
    return st.claim_application(application_id, manager_id)


def terminalize_application(st, application_id: str, manager_id: int, status: str):
    allowed, reason = st.manager_may_act_on_application(application_id, manager_id)
    if not allowed:
        raise DomainError(ErrorCode.FORBIDDEN, reason)
    if status not in {"closed", "cancelled"}:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Недопустимый статус завершения")
    app, error = st.terminalize_application(application_id, status=status)
    if app is None:
        raise DomainError(ErrorCode.CONFLICT, error or "Не удалось завершить заявку")
    terminal_notice(st, app)
    return app
