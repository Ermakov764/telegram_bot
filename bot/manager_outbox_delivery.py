"""Serialize delivery of persisted manager notifications through Telegram."""
import asyncio
import logging

from bot import bot_client
from bot.crm_outbox import outbox_delivery_failed, outbox_delivery_finished
from bot.formatting import escape_html
from bot.notification_events import OutboxEvent

log = logging.getLogger(__name__)
_outbox_locks: dict[str, asyncio.Lock] = {}


async def _send_quote(st, app, event: OutboxEvent, bot) -> None:
    from bot.customer_payment_webapp import (
        customer_quote_notify_kb,
        upsert_customer_payment_notice,
    )

    if not event.get("unread_recorded"):
        st.bump_customer_unread(app.id)
        event["unread_recorded"] = True
        st.save()
    body = (
        f"<b>Условия и оплата заявки {escape_html(app.customer_number or app.id[:8])}</b>\n"
        f"{escape_html(app.topic or 'Работа')}\n\n"
        f"Стоимость работы — {app.price_rub} ₽\n"
        f"Текущий платёж — {app.amount_due()} ₽\n\n"
        "Откройте экран оплаты. "
        "После перевода по реквизитам приложите чек и отправьте его на проверку.\n"
        "Вернуться к платежу можно через кнопку «Оплата» в меню бота."
    )
    await upsert_customer_payment_notice(
        bot, app, body,
        reply_markup=customer_quote_notify_kb(app.id, accept_quote=app.status == "quote_sent"),
    )
    st.save()


async def _send_event(st, app, event: OutboxEvent, bot) -> None:
    if event["kind"] == "quote":
        await _send_quote(st, app, event, bot)
    elif event["kind"] == "receipt":
        await bot.send_document(
            event["recipient"], event["receipt"]["file_id"], caption=escape_html(event["text"])
        )
    else:
        # Legacy text events may use a descriptive kind such as manager_materials.
        await bot.send_message(event["recipient"], escape_html(event["text"]))


async def flush_outbox(st, app, bot=None) -> None:
    from bot.crm_transactions import current_session
    from bot.crm_unit_of_work import current_working_set

    if current_session() is not None and not current_working_set().deliver_notifications:
        return
    async with _outbox_locks.setdefault(app.id, asyncio.Lock()):
        for event in app.manager_panel.get("outbox", []):
            if not event.get("pending"):
                continue
            try:
                if bot is None:
                    await bot_client.with_bot(lambda client: _send_event(st, app, event, client))
                else:
                    await _send_event(st, app, event, bot)
            except Exception as exc:
                log.exception("Manager panel notification pending for %s", app.id)
                outbox_delivery_failed(app, event, str(exc))
                continue
            outbox_delivery_finished(app, event)
            st.save()
