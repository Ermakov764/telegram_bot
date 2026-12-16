"""Serialize delivery of persisted manager notifications through Telegram."""
import asyncio
import logging

from bot import bot_client
from bot.crm_outbox import outbox_delivery_cancelled, outbox_delivery_failed, outbox_delivery_finished
from bot.formatting import escape_html
from bot.notification_events import OutboxEvent

log = logging.getLogger(__name__)
_outbox_locks: dict[str, asyncio.Lock] = {}


def _authorized_recipient(st, app, event: OutboxEvent) -> tuple[bool, int | None]:
    """Recheck current recipient right before legacy direct delivery."""
    applications = getattr(st, "applications", None)
    if not isinstance(applications, dict):
        return False, event.get("recipient")
    current = applications.get(app.id)
    if current is None:
        return True, None
    terminal = getattr(st, "_TERMINAL_APP_STATUSES", frozenset({"closed", "cancelled"}))
    if str(getattr(current, "status", "") or "").lower() in terminal and event.get("kind") not in {"payment_decision", "application_terminal"}:
        return True, None
    recipient = event.get("recipient")
    customer_id = getattr(current, "customer_telegram_id", None)
    if event.get("kind") in {"quote", "payment_decision"}:
        return True, customer_id or recipient
    if recipient == customer_id:
        return True, recipient
    from bot.manager_delivery import manager_recipients_for_application

    allowed = manager_recipients_for_application(current)
    if recipient in allowed:
        return True, recipient
    if len(allowed) == 1:
        return True, allowed[0]
    return True, None


async def _send_quote(st, app, event: OutboxEvent, bot) -> str | None:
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
    job_id = await upsert_customer_payment_notice(
        bot, app, body,
        reply_markup=customer_quote_notify_kb(app.id, accept_quote=app.status == "quote_sent"),
    )
    st.save()
    return job_id


async def _send_payment_decision(st, app, event, bot):
    from bot.customer_payment_webapp import customer_quote_notify_kb, upsert_customer_payment_notice

    number = escape_html(str(event["application_number"]))
    topic = escape_html(str(event["topic"]))
    text = escape_html(str(event["text"]))
    if event["outcome"] == "rejected":
        text = f"<b>Оплата не подтверждена</b>\n{text}"
        if event.get("amount_due"):
            text += f"\nК оплате — {event['amount_due']} ₽."
        text += "\nОткройте оплату, проверьте реквизиты и приложите новый чек."
    else:
        text = f"<b>{text}</b>"
        if event["order_created"] and not event["awaiting_payment"]:
            text += "\nЗаявка оформлена как заказ. Статус доступен в разделе «Мои заказы»."
    text += f"\nЗаявка {number} · {topic}"
    identifier = await upsert_customer_payment_notice(
        bot, app, text, reply_markup=customer_quote_notify_kb(app.id),
    )
    st.save()
    return identifier


async def _send_event(st, app, event: OutboxEvent, bot) -> None:
    if event["kind"] == "payment_decision":
        await _send_payment_decision(st, app, event, bot)
    elif event["kind"] == "quote":
        await _send_quote(st, app, event, bot)
    elif event["kind"] == "receipt":
        receipt = event["receipt"]
        file_id = str(receipt.get("file_id") or "")
        from bot.ufs_file_ref import ufs_version_from_file_id

        if file_id and ufs_version_from_file_id(file_id):
            from bot.file_download_token import signed_file_link_html

            await bot.send_message(
                event["recipient"],
                signed_file_link_html(
                    escape_html(event["text"]),
                    user_id=event["recipient"],
                    app_id=app.id,
                    file_id=file_id,
                    filename=str(receipt.get("name") or "чек"),
                ),
            )
        else:
            await bot.send_document(
                event["recipient"], receipt["file_id"], caption=escape_html(event["text"])
            )
    else:
        # Legacy text events may use a descriptive kind such as manager_materials.
        await bot.send_message(event["recipient"], escape_html(event["text"]))


async def flush_outbox(st, app, bot=None) -> None:
    from bot.crm_transactions import current_session

    if current_session() is not None:
        await _queue_outbox(st, app, current_session())
        return
    async with _outbox_locks.setdefault(app.id, asyncio.Lock()):
        for event in app.manager_panel.get("outbox", []):
            if not event.get("pending"):
                continue
            checked, recipient = _authorized_recipient(st, app, event)
            if checked and recipient is None:
                outbox_delivery_cancelled(app, event, "access_revoked")
                st.save()
                continue
            if recipient is not None:
                event["recipient"] = recipient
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



async def _queue_outbox(st, app, db):
    from bot.notification_queue import NotificationJob, enqueue

    for event in app.manager_panel.get("outbox", []):
        if not event.get("pending"):
            continue
        identifier = event.get("delivery_job_id")
        job = db.get(NotificationJob, identifier) if identifier else None
        if job is not None:
            if job.status == "delivered":
                outbox_delivery_finished(app, event)
            continue
        if event["kind"] == "payment_decision":
            identifier = await _send_payment_decision(st, app, event, None)
        elif event["kind"] == "quote":
            identifier = await _send_quote(st, app, event, None)
        else:
            identifier = "manager-outbox:" + event["id"]
            receipt = event.get("receipt") if event["kind"] == "receipt" else None
            manager_recipient = event.get("recipient") != getattr(app, "customer_telegram_id", None)
            enqueue(db, identifier, chat_id=event["recipient"], text=escape_html(event["text"]),
                    file_id=receipt["file_id"] if receipt else None,
                    application_id=app.id,
                    order_id=event.get("order_id"),
                    required_role="manager" if manager_recipient else None,
                    assignment_version=event.get("assignment_version"),
                    sensitive=bool(receipt),
                    file_name=str(receipt.get("name") or "чек") if receipt else None)
        event["delivery_job_id"] = identifier
    st.save()
