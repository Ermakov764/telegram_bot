"""После отклонения чека — повторная форма оплаты в переписке и клиенту."""

from __future__ import annotations

from typing import TYPE_CHECKING

from bot.storage import ApplicationDraft, store

if TYPE_CHECKING:
    from aiogram import Bot


def repeat_payment_thread_line(app: ApplicationDraft, *, reject_note: str) -> str | None:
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


def log_repeat_payment_form(
    app: ApplicationDraft, *, manager_id: int | None, reject_note: str
) -> bool:
    """Запись в переписку менеджера. True — форма с ценой и реквизитами отправлена в лог."""
    line = repeat_payment_thread_line(app, reject_note=reject_note)
    if not line:
        store.log_manager_out(
            app.id,
            "Оплата отклонена. Сумма или реквизиты не заполнены — "
            "нажмите «Форма оплаты» и отправьте клиенту вручную.",
            customer_telegram_id=app.customer_telegram_id,
            manager_telegram_id=manager_id,
            kind="text",
        )
        store.save()
        return False
    store.log_manager_out(
        app.id,
        line.strip(),
        customer_telegram_id=app.customer_telegram_id,
        manager_telegram_id=manager_id,
        kind="quote",
    )
    store.push_customer_message(
        app.customer_telegram_id,
        line.strip(),
        kind="quote",
        application_id=app.id,
    )
    store.save()
    return True


async def after_payment_rejected(
    bot: "Bot",
    app: ApplicationDraft,
    *,
    manager_id: int | None,
    note: str = "",
) -> None:
    from bot.customer_notify import notify_customer_manager_reply
    from bot.customer_payment_webapp import (
        customer_payment_public_base,
        notify_customer_payment_rejected,
    )

    resent = log_repeat_payment_form(app, manager_id=manager_id, reject_note=note)
    await notify_customer_payment_rejected(
        bot,
        app,
        note=note,
        manager_id=manager_id,
        form_resent=resent,
    )
    if resent and app.price_rub and not customer_payment_public_base():
        await notify_customer_manager_reply(
            bot,
            app,
            kind="quote",
            hint=f"{app.amount_due()} ₽ · повторная оплата",
            manager_id=manager_id,
        )
