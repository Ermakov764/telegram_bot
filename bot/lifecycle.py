"""Таймеры жизненного цикла: неактивные заявки, напоминания, зависшие офферы,
уведомления об отмене и возврате.

Вызывается из reminder_loop раз в 5 минут. Каждое уведомление помечается флагом
только после успешной доставки, поэтому при сбое Telegram оно повторится.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.config import settings
from bot.formatting import escape_html
from bot.queued_bot import access_context
from bot.storage import ApplicationDraft, MemoryStore, OrderDraft, store, utc_now_iso

log = logging.getLogger(__name__)

APP_INACTIVE_CANCEL = timedelta(days=7)
APP_PAYMENT_REMINDERS = (
    ("pay_24h", timedelta(hours=24)),
    ("pay_72h", timedelta(hours=72)),
    ("pay_6d", timedelta(days=6)),
)
QUOTE_WAIT_NUDGE = timedelta(minutes=10)
ORDER_MATCH_NUDGE = timedelta(hours=2)
REVIEW_ENDING_BEFORE = timedelta(hours=24)


def _parse(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def application_last_activity(st: MemoryStore, app: ApplicationDraft) -> datetime:
    """Последнее действие по заявке: создание, цена, сообщения, отказы оплаты."""
    candidates = [_parse(app.created_at), _parse(app.quoted_at)]
    for row in app.payment_reject_history or []:
        candidates.append(_parse(row.get("at")))
    for row in st.manager_inbox:
        if row.get("application_id") == app.id:
            candidates.append(_parse(row.get("at")))
    for rows in st.customer_inbox.values():
        for row in rows:
            if row.get("application_id") == app.id:
                candidates.append(_parse(row.get("at")))
    found = [c for c in candidates if c]
    return max(found) if found else datetime.now(timezone.utc)


def _managers_for_order(order: OrderDraft) -> list[int]:
    if order.manager_telegram_id:
        return [order.manager_telegram_id]
    return sorted(settings.manager_ids())


def _managers_for_app(st: MemoryStore, app: ApplicationDraft) -> list[int]:
    owner = st.application_claimed_by(app.id)
    if owner:
        return [owner]
    return sorted(settings.manager_ids())


async def _send(bot, user_id: int, text: str, kb: InlineKeyboardMarkup | None = None, *,
                application_id=None, order_id=None, required_role=None,
                assignment_version=None) -> bool:
    try:
        await bot.send_message(
            user_id, text, reply_markup=kb,
            **access_context(bot, application_id=application_id, order_id=order_id,
                             required_role=required_role, assignment_version=assignment_version),
        )
        return True
    except Exception:
        log.exception("lifecycle: не доставлено %s", user_id)
        return False


async def _send_any(bot, user_ids: list[int], text: str, kb=None, *,
                    application_id=None, order_id=None, required_role=None,
                    assignment_version=None) -> bool:
    ok = False
    for uid in user_ids:
        ok = await _send(bot, uid, text, kb, application_id=application_id, order_id=order_id,
                         required_role=required_role, assignment_version=assignment_version) or ok
    return ok


def cancel_request_kb(order_id: str) -> InlineKeyboardMarkup:
    short = order_id[:8]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Одобрить и вернуть деньги", callback_data=f"lc:cr:ok:{short}"),
                InlineKeyboardButton(text="❌ Отклонить", callback_data=f"lc:cr:no:{short}"),
            ]
        ]
    )


def refund_done_kb(order_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💸 Деньги возвращены", callback_data=f"lc:rf:done:{order_id[:8]}")]
        ]
    )


def resend_kb(order_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔁 Разослать офферы заново", callback_data=f"lc:resend:{order_id[:8]}")]
        ]
    )


def expire_stale_offers(st: MemoryStore, now: datetime) -> list[dict]:
    """Expire timed-out offers and promote the next ranked candidate."""
    from bot.matching import expire_pending_offers

    changed = expire_pending_offers(st, now=now)
    if changed:
        st.save()
    return changed


def expire_payment_deadlines(st: MemoryStore, now: datetime) -> int:
    changed = 0
    for app in st.applications.values():
        schedule = app.payment_schedule or app.payment_stages
        if not schedule:
            continue
        stage = schedule[min(max(0, app.current_stage), len(schedule) - 1)]
        if stage.get("payment_status") not in {"awaiting_payment", "partially_paid", "created"}:
            continue
        due = _parse(stage.get("due_at"))
        if due and due < now:
            stage["payment_status"] = "expired"
            changed += 1
    if changed:
        st.save()
    return changed


def _offers_state(st: MemoryStore, order: OrderDraft) -> tuple[int, int]:
    pending = rejected_or_expired = 0
    for o in st.executor_offers:
        if o.get("order_id") != order.id:
            continue
        if o.get("status") in {"pending", "queued"}:
            pending += 1
        elif o.get("status") in ("rejected", "expired"):
            rejected_or_expired += 1
    return pending, rejected_or_expired


async def cancel_inactive_applications(bot, st: MemoryStore, now: datetime) -> None:
    """Ранняя заявка без активности 7 суток → отменена."""
    early = {"awaiting_price", "quote_sent", "needs_materials", "awaiting_requisites", "awaiting_payment"}
    for app in list(st.applications.values()):
        if app.status not in early or st.has_open_payment_verify(app.id):
            continue
        if app.payment_stages and app.current_stage > 0:
            continue
        if now - application_last_activity(st, app) < APP_INACTIVE_CANCEL:
            continue
        updated, err = st.terminalize_application(app.id, status="cancelled")
        if not updated:
            log.warning("lifecycle: не удалось отменить %s: %s", app.id[:8], err)
            continue
        await _send(
            bot,
            app.customer_telegram_id,
            f"Заявка <code>{app.customer_number or app.id[:8]}</code> отменена: "
            "по ней не было действий больше 7 дней. Если работа ещё нужна, создайте новую заявку.",
            application_id=app.id,
        )


async def remind_unpaid_applications(bot, st: MemoryStore, now: datetime) -> None:
    for app in list(st.applications.values()):
        if app.status != "awaiting_payment" or st.has_open_payment_verify(app.id):
            continue
        idle = now - application_last_activity(st, app)
        passed = [k for k, threshold in APP_PAYMENT_REMINDERS if idle >= threshold]
        if not passed or app.reminder_flags.get(passed[-1]):
            continue
        left = max(0, (APP_INACTIVE_CANCEL - idle).days)
        text = (
            f"💳 Заявка <code>{app.id[:8]}</code> ждёт оплаты"
            + (f" ({app.amount_due()} ₽)" if app.amount_due() else "")
            + (". Следующая часть начнётся после подтверждения оплаты." if app.payment_stages and app.current_stage > 0 else f". Без оплаты она будет отменена примерно через {left} дн.")
            + " Нажмите «Оплатить» в карточке заявки или напишите менеджеру."
        )
        if await _send(bot, app.customer_telegram_id, text, application_id=app.id):
            now_iso = utc_now_iso()
            for key in passed:  # более ранние пороги не нужно слать позже
                app.reminder_flags.setdefault(key, now_iso)
            st.save()


async def nudge_managers(bot, st: MemoryStore, now: datetime) -> None:
    # Заявки, ожидающие цену
    for app in list(st.applications.values()):
        if app.status != "awaiting_price" or app.reminder_flags.get("quote_wait"):
            continue
        since = _parse(app.created_at)
        if not since or now - since < QUOTE_WAIT_NUDGE:
            continue
        text = (
            f"⏳ Заявка <code>{app.id[:8]}</code> ({escape_html(app.work_type_name)}) "
            "ждёт цену больше 4 часов. Заказчик не получает обновлений."
        )
        if await _send_any(bot, _managers_for_app(st, app), text,
                           application_id=app.id, required_role="manager"):
            app.reminder_flags["quote_wait"] = utc_now_iso()
            st.save()

    # Заказы без исполнителя
    for order in list(st.orders.values()):
        if order.status != "awaiting_executor":
            continue
        pending, dead = _offers_state(st, order)
        created = _parse(order.created_at)
        waiting = created and now - created >= ORDER_MATCH_NUDGE
        all_declined = pending == 0 and dead > 0
        if not (all_declined or waiting):
            continue
        version = f"{order.assignment_version}:{pending}:{dead}"
        if order.reminder_flags.get("offers_stuck") == version:
            continue
        reason = (
            "все исполнители отказались или не ответили"
            if all_declined
            else "никто не ответил и не принял заказ больше 2 часов"
        )
        text = (
            f"⚠️ Заказ <code>{order.id[:8]}</code> ({escape_html(order.work_type_name)}): {reason}.\n"
            "Можно разослать офферы заново, добавить исполнителей или отменить заказ с возвратом."
        )
        if await _send_any(bot, _managers_for_order(order), text, resend_kb(order.id),
                           application_id=order.application_id, order_id=order.id,
                           required_role="manager"):
            order.reminder_flags["offers_stuck"] = version
            st.save()


async def remind_review_ending(bot, st: MemoryStore, now: datetime) -> None:
    for order in list(st.orders.values()):
        if order.status != "delivered" or order.customer_accepted_at:
            continue
        if order.reminder_flags.get("review_ending") or order.review_notice_pending:
            continue
        deadline = _parse(order.review_deadline_at)
        if not deadline or not (now < deadline <= now + REVIEW_ENDING_BEFORE):
            continue
        app = st.applications.get(order.application_id)
        ending = "Откройте файлы и примите часть или отправьте её на доработку." if app and app.payment_stages else "Откройте файлы и примите работу или отправьте на доработку — иначе заказ закроется сам."
        text = (
            f"⏰ По заказу <code>{order.id[:8]}</code> срок проверки заканчивается в течение суток. "
            + ending
        )
        if await _send(bot, order.customer_telegram_id, text,
                       application_id=order.application_id, order_id=order.id):
            order.reminder_flags["review_ending"] = deadline.isoformat()
            st.save()


async def deliver_cancel_and_refund_notices(bot, st: MemoryStore) -> None:
    for order in list(st.orders.values()):
        req = order.cancel_request
        if req and req.get("status") == "pending" and not req.get("manager_notified"):
            text = (
                f"🛑 Заказчик просит отменить заказ <code>{order.id[:8]}</code> "
                f"({escape_html(order.work_type_name)}).\nПричина: {escape_html(req.get('reason', ''))}"
            )
            if await _send_any(bot, _managers_for_order(order), text, cancel_request_kb(order.id),
                               application_id=order.application_id, order_id=order.id,
                               required_role="manager"):
                req["manager_notified"] = True
                st.save()
        if req and req.get("status") == "declined" and not req.get("customer_notified"):
            note = req.get("note") or "Свяжитесь с менеджером для уточнения."
            text = f"Запрос на отмену заказа <code>{order.id[:8]}</code> отклонён. {escape_html(note)}"
            if await _send(bot, order.customer_telegram_id, text,
                           application_id=order.application_id, order_id=order.id):
                req["customer_notified"] = True
                st.save()

        refund = order.refund
        if not refund:
            continue
        if refund.get("status") == "pending":
            if not refund.get("customer_notified"):
                amount = refund.get("amount_rub")
                text = (
                    f"Заказ <code>{order.id[:8]}</code> отменён: {escape_html(refund.get('reason', ''))}.\n"
                    + (f"Возврат оплаты: {amount} ₽. " if amount is not None else "")
                    + "Менеджер переведёт деньги, мы сообщим."
                )
                if await _send(bot, order.customer_telegram_id, text,
                               application_id=order.application_id, order_id=order.id):
                    refund["customer_notified"] = True
                    st.save()
            if not refund.get("executor_notified") and refund.get("executor_id"):
                text = f"Заказ <code>{order.id[:8]}</code> отменён заказчиком/менеджером. Работу по нему можно прекратить."
                if await _send(bot, int(refund["executor_id"]), text,
                               application_id=order.application_id, order_id=order.id,
                               required_role="executor", assignment_version=order.assignment_version):
                    refund["executor_notified"] = True
                    st.save()
            if not refund.get("manager_prompted"):
                amount = refund.get("amount_rub")
                text = (
                    f"💸 Верните оплату по заказу <code>{order.id[:8]}</code>"
                    + (f": {amount} ₽" if amount is not None else "")
                    + ". После перевода нажмите кнопку."
                )
                if await _send_any(bot, _managers_for_order(order), text, refund_done_kb(order.id),
                                   application_id=order.application_id, order_id=order.id,
                                   required_role="manager"):
                    refund["manager_prompted"] = True
                    st.save()
        elif refund.get("status") == "paid" and not refund.get("customer_done_notified"):
            text = f"💸 Оплата по заказу <code>{order.id[:8]}</code> возвращена."
            if refund.get("note"):
                text += f"\n{escape_html(refund['note'])}"
            if await _send(bot, order.customer_telegram_id, text,
                           application_id=order.application_id, order_id=order.id):
                refund["customer_done_notified"] = True
                st.save()


async def run_lifecycle_tick(bot, st: MemoryStore = store, now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    expire_payment_deadlines(st, now)
    from bot.matching import release_expired_pauses

    if release_expired_pauses(st, now=now):
        st.save()
    changed = expire_stale_offers(st, now)
    promoted = [row for row in changed if row.get("status") == "pending" and not row.get("notified_at")]
    if promoted:
        from bot.executor_offers import notify_pending_offers

        await notify_pending_offers(bot, promoted)
    await cancel_inactive_applications(bot, st, now)
    await remind_unpaid_applications(bot, st, now)
    await nudge_managers(bot, st, now)
    await remind_review_ending(bot, st, now)
    await deliver_cancel_and_refund_notices(bot, st)
    from bot.sla import run_sla_tick

    await run_sla_tick(bot, st, now)
