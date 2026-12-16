"""Application quoting and payment-form operations, independent of transport."""
from __future__ import annotations

from bot.domain_errors import DomainError, ErrorCode


def quote_parts_note(app, price) -> str:
    parts_note = ""
    if app.payment_stages:
        parts_note = (
            "\n"
            + "\n".join(
                f"Часть {i + 1}: {s['description']} — {s['amount_rub']} ₽"
                for i, s in enumerate(app.payment_stages)
            )
            + "\nСейчас оплачивается часть 1."
        )
    elif app.parts_count:
        parts_note = f" (~{price // app.parts_count} ₽/часть)"
    return parts_note


def _application(store, app_id: str, manager_id: int):
    app = store.applications.get(app_id) or store.find_by_id_prefix(app_id[:8])
    if not app:
        raise DomainError(ErrorCode.NOT_FOUND, "Заявка не найдена")
    ok_act, tip = store.manager_may_act_on_application(app.id, manager_id)
    if not ok_act:
        raise DomainError(ErrorCode.FORBIDDEN, tip)
    return app


def set_quote(store, app_id: str, manager_id: int, *, price_rub: int,
              payment_requisites: str, payment_stages=None) -> dict:
    app = _application(store, app_id, manager_id)
    if app.status != "awaiting_price":
        raise DomainError(ErrorCode.BAD_REQUEST, "Цена уже согласована для этой заявки")
    req = payment_requisites.strip()
    stages = payment_stages
    if stages is not None and (
        len(stages) != 3
        or sum(stage["amount_rub"] for stage in stages) != price_rub
        or any(not stage["description"].strip() for stage in stages)
    ):
        raise DomainError(
            ErrorCode.VALIDATION_ERROR, "Укажите три части с суммами, равными общей стоимости"
        )
    updated = store.set_quoted(app.id, price_rub, payment_requisites=req, payment_stages=stages)
    if not updated:
        raise DomainError(ErrorCode.BAD_REQUEST, "Не удалось сохранить цену")
    parts_note = quote_parts_note(updated, price_rub)
    thread_line = (
        f"Согласована цена: {price_rub} ₽{parts_note}.\n"
        f"Реквизиты:\n{req}\n"
        "Оплата — экран «Оплатить» или чек в боте."
    )
    store.log_manager_out(
        updated.id,
        thread_line.strip(),
        customer_telegram_id=updated.customer_telegram_id,
        manager_telegram_id=manager_id,
        kind="quote",
    )
    store.push_customer_message(
        updated.customer_telegram_id,
        thread_line.strip(),
        kind="quote",
        application_id=updated.id,
    )

    from bot.crm_outbox import append_manager_outbox

    append_manager_outbox(updated, kind="quote", unread_recorded=True)
    store.save()
    return {
        "application_id": updated.id,
        "status": updated.status,
        "price_rub": price_rub,
        "payment_requisites": req,
    }


def update_payment_form(store, app_id: str, manager_id: int, *, price_rub: int,
                        payment_requisites: str) -> dict:
    """Обновить сумму и реквизиты, пока клиент ещё не отправил чек на проверку."""
    app = _application(store, app_id, manager_id)
    if app.status != "awaiting_payment":
        raise DomainError(ErrorCode.BAD_REQUEST, "Форма оплаты только для статуса «ожидает оплаты»")
    if store.has_open_payment_verify(app.id):
        raise DomainError(ErrorCode.CONFLICT, "Чек уже на проверке — дождитесь решения")
    req = payment_requisites.strip()
    updated = store.update_payment_form(app.id, price_rub, payment_requisites=req)
    if not updated:
        raise DomainError(ErrorCode.BAD_REQUEST, "Не удалось сохранить форму оплаты")
    parts_note = ""
    if updated.parts_count:
        parts_note = f" (~{price_rub // updated.parts_count} ₽/часть)"
    thread_line = (
        f"Форма оплаты: {price_rub} ₽{parts_note}.\n"
        f"Реквизиты:\n{req}\n"
        "Оплата — экран «Оплатить» в боте."
    )
    store.log_manager_out(
        updated.id,
        thread_line.strip(),
        customer_telegram_id=updated.customer_telegram_id,
        manager_telegram_id=manager_id,
        kind="quote",
    )
    store.push_customer_message(
        updated.customer_telegram_id,
        thread_line.strip(),
        kind="quote",
        application_id=updated.id,
    )

    from bot.crm_outbox import append_manager_outbox

    append_manager_outbox(updated, kind="quote", unread_recorded=True)
    store.save()
    return {
        "application_id": updated.id,
        "status": updated.status,
        "price_rub": price_rub,
        "payment_requisites": req,
    }
