"""Очередь «срочное» и подсказки для Mini App менеджера."""

from __future__ import annotations

from bot.domain_statuses import ApplicationStatus
from bot.storage import ApplicationDraft, store

ATTENTION_LABEL = {
    "payment": "Проверить оплату",
    "price": "Согласовать цену",
    "new_pool": "Взять в работу",
    "awaiting_payment": "Ждём чек",
    "payment_form": "Форма оплаты",
}


def action_hint(app: ApplicationDraft, *, manager_telegram_id: int, can_act: bool) -> str:
    if store.has_open_payment_verify(app.id) and can_act:
        return ATTENTION_LABEL["payment"]
    if app.status == ApplicationStatus.AWAITING_PRICE and can_act:
        return ATTENTION_LABEL["price"]
    if app.status == ApplicationStatus.AWAITING_PAYMENT and can_act:
        if store.has_open_payment_verify(app.id):
            return ATTENTION_LABEL["payment"]
        if not (app.price_rub and (app.payment_requisites or "").strip()):
            return ATTENTION_LABEL["payment_form"]
        return ATTENTION_LABEL["awaiting_payment"]
    claimed = store.application_claimed_by(app.id)
    if claimed is None and app.status == ApplicationStatus.AWAITING_PRICE:
        return ATTENTION_LABEL["new_pool"]
    if can_act and store.client_messages_for_app(app.id):
        return "Ответить клиенту"
    owner = store.application_claimed_by(app.id)
    if owner and owner != manager_telegram_id:
        return f"Ведёт менеджер tg:{owner}"
    return ""


def manager_attention_entries(
    manager_telegram_id: int,
) -> list[tuple[int, ApplicationDraft, str]]:
    """(priority, app, attention_kind) — выше priority = раньше в списке."""
    out: list[tuple[int, ApplicationDraft, str]] = []
    seen: set[str] = set()

    def add(app: ApplicationDraft, priority: int, kind: str) -> None:
        if app.id in seen:
            return
        seen.add(app.id)
        out.append((priority, app, kind))

    for app in store.manager_in_progress_applications(manager_telegram_id):
        if store.active_order_for_application(app.id) and not (app.payment_stages and app.status == ApplicationStatus.AWAITING_PAYMENT):
            continue
        if store.has_open_payment_verify(app.id):
            add(app, 100, "payment")
        elif app.status == ApplicationStatus.AWAITING_PRICE:
            add(app, 85, "price")
        elif app.status == ApplicationStatus.AWAITING_PAYMENT:
            add(app, 55, "awaiting_payment")

    for app in store.manager_new_pool_applications():
        add(app, 70, "new_pool")

    out.sort(key=lambda x: (-x[0], x[1].created_at))
    return out


def manager_attention_applications(
    manager_telegram_id: int,
) -> list[tuple[ApplicationDraft, str]]:
    return [(app, kind) for _, app, kind in manager_attention_entries(manager_telegram_id)]
