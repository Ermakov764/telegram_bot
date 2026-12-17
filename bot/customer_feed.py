"""Persistent customer action cards, refreshed from current CRM state."""
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.application_status import application_status_label
from bot.crm_transactions import current_session
from bot.customer_payment_webapp import customer_payment_webapp_button
from bot.domain_statuses import TERMINAL_STATUSES


def _date(value):
    if not value:
        return "Не указан"
    try:
        date = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if date.tzinfo is None:
            return "Не указан"
        return date.astimezone(ZoneInfo("Europe/Moscow")).strftime("%d.%m.%Y %H:%M МСК")
    except (ValueError, TypeError):
        return "Не указан"


def _manager_name(manager_id):
    from bot import crm_db
    from sqlalchemy import select

    if crm_db.crm_pg_enabled():
        crm_db.init_crm_db()
        with crm_db.session() as db:
            name = db.scalar(select(crm_db.StaffInvitationRow.name).where(
                crm_db.StaffInvitationRow.claimed_id == manager_id,
                crm_db.StaffInvitationRow.state == "approved",
            ).order_by(crm_db.StaffInvitationRow.updated_at.desc()).limit(1))
            if name:
                return name
    return str(manager_id)


def feed_card(st, app):
    order = st.order_for_application(app.id)
    if app.status == "draft" or (order.status if order else app.status) in TERMINAL_STATUSES:
        return None
    history = st.conversation_for_application(app.id, limit=None)
    # Reading a message does not fulfil a request for a response.
    system_ids = {row.get("msg_id") for row in st.manager_inbox
                  if row.get("application_id") == app.id and row.get("type") == "manager_out"
                  and row.get("kind") in {"quote", "payment_ok", "payment_reject"}}
    replies = [row for row in history if row.get("label") not in {"цена", "отклонение оплаты"}
               and row.get("msg_id") not in system_ids]
    last = replies[-1] if replies else None
    needs_reply = bool(last and last.get("who") == "manager")
    due = app.amount_due()
    needs_payment = (app.status == "awaiting_payment" and not st.has_open_payment_verify(app.id)
                     and due and due > 0 and app.customer_requisites())
    needs_review = bool(order and order.status == "delivered"
                        and not any(row.get("status") == "open" for row in order.disputes))
    if not (needs_reply or needs_payment or needs_review):
        return None
    actions = []
    buttons = []
    prefix = app.id[:8]
    if needs_payment:
        actions.append("Ожидает оплаты")
        button = customer_payment_webapp_button(app.id)
        if button:
            button.text = "Оплатить"
        buttons.append([button or InlineKeyboardButton(text="Оплатить", callback_data=f"cust:pay:req:{prefix}")])
    if needs_review:
        from bot.customer_acceptance import acceptance_keyboard
        actions.append("Проверьте работу")
        buttons.extend(acceptance_keyboard(order, st).inline_keyboard)
    if needs_reply:
        actions.append("Ответьте менеджеру")
    buttons.append([InlineKeyboardButton(text="Ответить" if needs_reply else "Написать менеджеру",
                                         callback_data=f"cust:chat:{prefix}")])
    number = (order.number or order.id[:8]) if order else (app.customer_number or prefix)
    title = "Заказ" if order else "Заявка"
    price = f"{app.price_rub:,} ₽".replace(",", " ") if app.price_rub is not None else "Ещё не согласована"
    lines = [f"<b>{title} №{escape(number)}</b>", f"Название — {escape(app.topic[:300])}",
             f"Категория — {escape(app.work_type_name)}", f"Срок сдачи — {_date(app.customer_deadline_at)}",
             f"Создана — {_date(app.created_at)}", f"Сумма — {price}",
             f"<b>{escape(application_status_label(app, st))} · {' · '.join(actions)}</b>"]
    manager = (order.manager_telegram_id if order else None) or st.application_claimed_by(app.id)
    if manager:
        lines.append(f"Менеджер — {escape(_manager_name(manager))}")
    if needs_reply:
        lines.append(f"\n{escape(str(last.get('text') or 'Менеджер отправил файл.')[:1000])}")
    if needs_payment:
        lines.append(f"\nФорма оплаты на <b>{due:,} ₽</b>.".replace(",", " "))
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=buttons)


async def refresh_customer_feed(bot, st, user_id):
    if st.get_role(user_id) != "customer":
        return
    from bot.notification_cards import enqueue_card

    for app in sorted(st.applications.values(), key=lambda value: value.created_at):
        if app.customer_telegram_id != user_id:
            continue
        card = feed_card(st, app)
        metadata = app.manager_panel
        active = card is not None
        if card is None:
            if not metadata.get("customer_feed_active"):
                continue
            card = (f"<b>Заявка {escape(app.customer_number or app.id[:8])}</b>\n"
                    "Сейчас действий от вас не требуется.", InlineKeyboardMarkup(inline_keyboard=[]))
        text, keyboard = card
        db = current_session()
        if db is not None:
            enqueue_card(db, metadata, key="customer_feed", chat_id=user_id, text=text,
                         reply_markup=keyboard, application_id=app.id)
        else:
            mid = metadata.get("customer_feed_mid")
            try:
                if mid:
                    await bot.edit_message_text(text, chat_id=user_id, message_id=mid, reply_markup=keyboard)
                else:
                    sent = await bot.send_message(user_id, text, reply_markup=keyboard)
                    metadata["customer_feed_mid"] = sent.message_id
            except TelegramBadRequest as exc:
                reason = str(exc).lower()
                if "message to edit not found" in reason or "message can't be edited" in reason:
                    sent = await bot.send_message(user_id, text, reply_markup=keyboard)
                    metadata["customer_feed_mid"] = sent.message_id
                elif "message is not modified" not in reason:
                    raise
        metadata["customer_feed_active"] = active
        st.save()
