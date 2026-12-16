"""Manager workflow orchestration with explicit store and notification runner."""

from __future__ import annotations
from bot.manager_presenters import (
    application_item,
)
from bot.domain_errors import DomainError, ErrorCode


async def post_quote(store, app_id, body, user):
    app = store.applications.get(app_id) or store.find_by_id_prefix(app_id[:8])
    if not app:
        raise DomainError(ErrorCode.NOT_FOUND, "Заявка не найдена")
    ok_act, tip = store.manager_may_act_on_application(app.id, user.telegram_id)
    if not ok_act:
        raise DomainError(ErrorCode.FORBIDDEN, tip)
    if app.status != "awaiting_price":
        raise DomainError(ErrorCode.BAD_REQUEST, "Цена уже согласована для этой заявки")
    req = body.payment_requisites.strip()
    stages = (
        [stage.model_dump() for stage in body.payment_stages]
        if body.payment_stages is not None
        else None
    )
    if stages is not None and (
        len(stages) != 3
        or sum(stage["amount_rub"] for stage in stages) != body.price_rub
        or any(not stage["description"].strip() for stage in stages)
    ):
        raise DomainError(
            ErrorCode.VALIDATION_ERROR, "Укажите три части с суммами, равными общей стоимости"
        )
    updated = store.set_quoted(
        app.id, body.price_rub, payment_requisites=req, payment_stages=stages
    )
    if not updated:
        raise DomainError(ErrorCode.BAD_REQUEST, "Не удалось сохранить цену")
    parts_note = quote_parts_note(updated, body.price_rub)
    thread_line = (
        f"Согласована цена: {body.price_rub} ₽{parts_note}.\n"
        f"Реквизиты:\n{req}\n"
        "Оплата — экран «Оплатить» или чек в боте."
    )
    store.log_manager_out(
        updated.id,
        thread_line.strip(),
        customer_telegram_id=updated.customer_telegram_id,
        manager_telegram_id=user.telegram_id,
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
        "price_rub": body.price_rub,
        "payment_requisites": req,
    }


async def post_payment_form(store, app_id, body, user):
    """Обновить сумму и реквизиты, пока клиент ещё не отправил чек на проверку."""
    app = store.applications.get(app_id) or store.find_by_id_prefix(app_id[:8])
    if not app:
        raise DomainError(ErrorCode.NOT_FOUND, "Заявка не найдена")
    ok_act, tip = store.manager_may_act_on_application(app.id, user.telegram_id)
    if not ok_act:
        raise DomainError(ErrorCode.FORBIDDEN, tip)
    if app.status != "awaiting_payment":
        raise DomainError(ErrorCode.BAD_REQUEST, "Форма оплаты только для статуса «ожидает оплаты»")
    if store.has_open_payment_verify(app.id):
        raise DomainError(ErrorCode.CONFLICT, "Чек уже на проверке — дождитесь решения")
    req = body.payment_requisites.strip()
    updated = store.update_payment_form(app.id, body.price_rub, payment_requisites=req)
    if not updated:
        raise DomainError(ErrorCode.BAD_REQUEST, "Не удалось сохранить форму оплаты")
    parts_note = ""
    if updated.parts_count:
        parts_note = f" (~{body.price_rub // updated.parts_count} ₽/часть)"
    thread_line = (
        f"Форма оплаты: {body.price_rub} ₽{parts_note}.\n"
        f"Реквизиты:\n{req}\n"
        "Оплата — экран «Оплатить» в боте."
    )
    store.log_manager_out(
        updated.id,
        thread_line.strip(),
        customer_telegram_id=updated.customer_telegram_id,
        manager_telegram_id=user.telegram_id,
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
    item = application_item(store, updated, manager_telegram_id=user.telegram_id)
    return {
        "application_id": updated.id,
        "status": updated.status,
        "price_rub": body.price_rub,
        "payment_requisites": req,
        "application": item,
    }


def quote_parts_note(app, price):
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
