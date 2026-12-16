"""Order mutations independent of HTTP and Telegram delivery."""
from datetime import datetime, timezone

from bot.domain_errors import DomainError, ErrorCode
from bot.domain_models import OrderDraft
from bot.domain_statuses import TERMINAL_STATUSES


def actionable_order(st, order_id: str, manager_id: int) -> OrderDraft:
    order = st.orders.get(order_id)
    if order is None:
        order = st.find_order_by_id_prefix(order_id[:8])
    if order is None:
        raise DomainError(ErrorCode.NOT_FOUND, "Заказ не найден")
    allowed, tip = st.manager_may_act_on_order(order.id, manager_id)
    if not allowed:
        raise DomainError(ErrorCode.FORBIDDEN, tip)
    return order


def resume_executor(st, order_id: str, manager_id: int) -> OrderDraft:
    order = actionable_order(st, order_id, manager_id)
    updated, error = st.resume_executor(order.id, manager_id)
    if not updated:
        raise DomainError(ErrorCode.CONFLICT, error or "Действие недоступно")
    return order


def acknowledge_acceptance(st, order_id: str, manager_id: int) -> None:
    order = actionable_order(st, order_id, manager_id)
    order.executor_acceptance_seen = True
    st.save()


def set_deadline(st, order_id: str, manager_id: int, deadline_at: str | None) -> OrderDraft:
    order = actionable_order(st, order_id, manager_id)
    if order.status in TERMINAL_STATUSES:
        raise DomainError(ErrorCode.CONFLICT, "Заказ закрыт")
    value = None
    if deadline_at:
        try:
            parsed = datetime.fromisoformat(deadline_at.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                raise ValueError("timezone required")
            value = parsed.astimezone(timezone.utc).isoformat()
        except ValueError as exc:
            raise DomainError(ErrorCode.BAD_REQUEST, "Укажите дату и время с часовым поясом") from exc
    order.deadline_at = value
    order.reminder_flags.pop("deadline_soon", None)
    order.reminder_flags.pop("deadline_overdue", None)
    st.save()
    return order


def executor_chat_order(st, order_id, manager_id, *, sending=False):
    order = actionable_order(st, order_id, manager_id)
    if not order.executor_telegram_id:
        raise DomainError(ErrorCode.CONFLICT, "Чат доступен после принятия заказа исполнителем")
    if sending and order.status in st._TERMINAL_ORDER_STATUSES:
        raise DomainError(ErrorCode.CONFLICT, "Заказ закрыт")
    return order


def claim_order(st, order_id: str, manager_id: int):
    if st.order_claimed_by(order_id) == manager_id:
        return True, None
    return st.claim_order(order_id, manager_id)


def advance_order(st, order_id: str, manager_id: int, action: str):
    order = actionable_order(st, order_id, manager_id)
    if order.executor_telegram_id and action == "submit_review":
        raise DomainError(ErrorCode.CONFLICT, "Исполнитель должен передать работу через бота")
    if st.submissions_for_order(order.id) and action == "accept_quality":
        raise DomainError(ErrorCode.CONFLICT, "Используйте проверку переданной работы")
    updated, error = st.advance_order(order.id, action=action)
    if updated is None:
        raise DomainError(ErrorCode.CONFLICT, error or "Не удалось изменить статус")
    # Delivery acceptance is persisted by advance_order and picked up by the worker.
    return updated


def terminalize_order(st, order_id: str, manager_id: int, status: str):
    from services.crm.modules.applications.lifecycle import terminal_notice

    order = actionable_order(st, order_id, manager_id)
    if status not in {"closed", "cancelled"}:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Недопустимый статус завершения")
    updated, error = st.terminalize_order(order.id, status=status)
    if updated is None:
        raise DomainError(ErrorCode.CONFLICT, error or "Не удалось изменить статус")
    app = st.applications.get(updated.application_id)
    if app and updated.status != "payout_pending":
        terminal_notice(st, app)
    return updated
