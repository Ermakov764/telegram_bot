"""Действия менеджера для Mini App (те же побочные эффекты, что в handlers/manager.py)."""

from __future__ import annotations

import logging

from aiogram import Bot

from bot.customer_notify import notify_customer_manager_reply
from bot.formatting import escape_html, status_label
from bot.forum_topics import (
    forum_topic_linked,
    notify_inbox_application_claimed,
    on_application_terminal,
    open_forum_topic,
    post_application_opened,
    send_to_forum,
    topic_is_open,
)
from bot.storage import store

log = logging.getLogger("webapp_manager")


async def claim_application(bot: Bot, app, *, manager_id: int) -> tuple[bool, str | None]:
    owner = store.application_claimed_by(app.id)
    if owner == manager_id:
        return True, None
    ok, err = store.claim_application(app.id, manager_id)
    if not ok:
        return False, err
    try:
        await notify_inbox_application_claimed(bot, app, manager_id)
    except Exception:
        log.exception("notify inbox claimed app=%s", app.id[:8])
    return True, None


async def complete_application(
    bot: Bot, app, *, manager_id: int
) -> tuple[bool, str | None]:
    updated, err = store.terminalize_application(app.id, status="closed")
    if not updated:
        return False, err
    try:
        await on_application_terminal(bot, updated, manager_id=manager_id)
    except Exception:
        log.exception("complete app forum/inbox app=%s", app.id[:8])
    return True, None


async def claim_order(bot: Bot, order, *, manager_id: int) -> tuple[bool, str | None]:
    owner = store.order_claimed_by(order.id)
    if owner == manager_id:
        return True, None
    ok, err = store.claim_order(order.id, manager_id)
    if not ok:
        return False, err
    return True, None


async def advance_order_step(
    bot: Bot, order, *, manager_id: int, action: str
) -> tuple[bool, str | None]:
    _ = manager_id
    updated, err = store.advance_order(order.id, action=action)
    if not updated:
        return False, err
    app = store.applications.get(updated.application_id)
    if app and action in ("accept_quality", "deliver_accepted") and updated.status == "delivered":
        from bot.customer_acceptance import send_acceptance_notice
        await send_acceptance_notice(bot, updated)
        try:
            await notify_customer_manager_reply(
                bot,
                app,
                kind="message",
                hint="Работа выдана. Вопросы по правкам — «Диалог с менеджером».",
                manager_id=manager_id,
            )
        except Exception:
            log.exception("order deliver notify app=%s", app.id[:8])
    return True, None


async def complete_order(
    bot: Bot, order, *, manager_id: int
) -> tuple[bool, str | None]:
    updated, err = store.terminalize_order(order.id, status="closed")
    if not updated:
        return False, err
    if updated.status == "payout_pending":
        from bot.executor_payout import notify_payout_started
        await notify_payout_started(bot, updated)
        return True, None
    app = store.applications.get(updated.application_id)
    if app:
        try:
            await on_application_terminal(bot, app, manager_id=manager_id)
        except Exception:
            log.exception("close order forum/inbox app=%s", app.id[:8])
    return True, None


async def refuse_order(
    bot: Bot, order, *, manager_id: int
) -> tuple[bool, str | None]:
    updated, err = store.terminalize_order(order.id, status="cancelled")
    if not updated:
        return False, err
    app = store.applications.get(updated.application_id)
    if app:
        try:
            await on_application_terminal(bot, app, manager_id=manager_id)
        except Exception:
            log.exception("refuse order forum/inbox app=%s", app.id[:8])
    return True, None


async def refuse_application(
    bot: Bot, app, *, manager_id: int
) -> tuple[bool, str | None]:
    updated, err = store.terminalize_application(app.id, status="cancelled")
    if not updated:
        return False, err
    try:
        await on_application_terminal(bot, updated, manager_id=manager_id)
    except Exception:
        log.exception("refuse app forum/inbox app=%s", app.id[:8])
    return True, None


async def confirm_payment(
    bot: Bot,
    app,
    *,
    manager_id: int,
    actual_amount: int | None = None,
    comment: str = "",
) -> tuple[object | None, str | None]:
    updated, err = store.confirm_payment(
        app.id,
        actual_amount=actual_amount,
        manager_id=manager_id,
        actor_id=manager_id,
        manager_comment=comment,
    )
    if not updated:
        return None, err
    if updated.status == "awaiting_payment":
        line = (
            "Поступление зафиксировано частично. "
            f"Осталось доплатить {updated.amount_due()} ₽."
        )
    else:
        line = "Оплата подтверждена — заявка в работе."
    store.log_manager_out(
        updated.id,
        f"Менеджер: {line}",
        customer_telegram_id=updated.customer_telegram_id,
        manager_telegram_id=manager_id,
        kind="payment_ok",
    )
    await notify_customer_manager_reply(
        bot,
        updated,
        kind="message",
        hint=line,
        manager_id=manager_id,
    )
    await send_to_forum(
        bot,
        updated,
        f"✅ <b>Оплата подтверждена</b> · статус: {status_label(updated.status)}",
    )
    order = store.order_for_application(updated.id)
    if order:
        from bot.executor_offers import notify_pending_offers

        pending = [
            o
            for o in store.executor_offers
            if o.get("order_id") == order.id and o.get("status") == "pending"
        ]
        if pending:
            await notify_pending_offers(bot, pending)
            await notify_customer_manager_reply(
                bot,
                updated,
                kind="message",
                hint="Оплата подтверждена. Менеджер подбирает исполнителя.",
                manager_id=manager_id,
            )
        elif order.status == "in_progress":
            await notify_customer_manager_reply(
                bot,
                updated,
                kind="message",
                hint=(
                    "Оплата подтверждена. Заказ в работе."
                ),
                manager_id=manager_id,
            )
    return updated, None


async def reject_payment(
    bot: Bot, app, *, manager_id: int, note: str = ""
) -> tuple[object | None, str | None]:
    updated, err = store.reject_payment(app.id, manager_id=manager_id, note=note)
    if not updated:
        return None, err
    await send_to_forum(
        bot,
        updated,
        f"⚠️ <b>Оплата не подтверждена</b> · статус: {status_label(updated.status)}",
    )
    from bot.payment_reject_followup import after_payment_rejected

    await after_payment_rejected(
        bot, updated, manager_id=manager_id, note=note
    )
    return updated, None


async def ensure_forum_topic(
    bot: Bot, app, *, manager_id: int
) -> tuple[str | None, str]:
    """
    Создать тему, если ещё нет. Возвращает (error, status).
    status: exists | created | closed | failed
    """
    _ = manager_id
    if forum_topic_linked(app) and app.forum_topic_closed:
        return "Тема закрыта. В группе можно возобновить вручную.", "closed"
    had_topic = topic_is_open(app)
    ok = await open_forum_topic(bot, app)
    fresh = store.applications.get(app.id) or app
    if not ok or not topic_is_open(fresh):
        return (
            "Не удалось создать тему. Проверьте MANAGER_FORUM_CHAT_ID и права бота.",
            "failed",
        )
    if not had_topic:
        await post_application_opened(bot, fresh)
        for row in store.conversation_for_application(fresh.id, limit=8):
            who = "Клиент" if row.get("who") == "client" else "Менеджер"
            await send_to_forum(
                bot,
                fresh,
                f"<i>↩ {who}</i>: {escape_html((row.get('text') or '')[:500])}",
            )
        return None, "created"
    return None, "exists"
