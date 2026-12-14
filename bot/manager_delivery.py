"""Адресная доставка событий менеджерам в личные сообщения."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterable
from uuid import uuid4

from bot.event_contracts import EVENT_SCHEMA_VERSION, ManagerNotification
from bot.config import settings

log = logging.getLogger("manager_delivery")
_notification_lock: asyncio.Lock | None = None


def _clean_recipients(
    manager_ids: Iterable[int | None], *, exclude: Iterable[int] = ()
) -> list[int]:
    excluded = {int(value) for value in exclude if value is not None}
    return sorted(
        {
            int(value)
            for value in manager_ids
            if value is not None and int(value) not in excluded
        }
    )


def manager_recipients_for_application(app, *, exclude: Iterable[int] = ()) -> list[int]:
    """Ответственный менеджер; для свободной заявки — все действующие менеджеры."""
    from bot.storage import store

    owner = store.application_claimed_by(app.id)
    manager_ids = {owner} if owner else set(settings.manager_ids())
    return _clean_recipients(
        manager_ids, exclude={app.customer_telegram_id, *exclude}
    )


def manager_recipients_for_order(order, *, exclude: Iterable[int] = ()) -> list[int]:
    """Ответственный менеджер заказа; если его нет — все действующие менеджеры."""
    manager_ids = (
        {order.manager_telegram_id}
        if order.manager_telegram_id
        else set(settings.manager_ids())
    )
    return _clean_recipients(
        manager_ids, exclude={order.customer_telegram_id, *exclude}
    )


def queue_manager_event(
    app,
    *,
    key: str,
    text: str,
    file_id: str | None = None,
    content_kind: str = "text",
    keyboard: str = "open",
    file_name: str | None = None,
) -> ManagerNotification:
    """Сохранить событие до успешной доставки всем актуальным получателям."""
    from bot.storage import store, utc_now_iso

    existing = next(
        (row for row in store.manager_notifications if row.get("key") == key),
        None,
    )
    if existing:
        return existing
    row = {
        "id": uuid4().hex,
        "schema_version": EVENT_SCHEMA_VERSION,
        "key": key,
        "application_id": app.id,
        "text": text,
        "file_id": file_id,
        "content_kind": content_kind,
        "keyboard": keyboard,
        "sent_to": [],
        "created_at": utc_now_iso(),
    }
    if file_name:
        row["file_name"] = file_name
    store.manager_notifications.append(row)
    store.save()
    return row


def _event_keyboard(event: dict, app):
    if event.get("keyboard") == "payment_review":
        from bot.keyboards import manager_payment_review_kb

        return manager_payment_review_kb(
            app.id, app.payment_receipt_version if app.payment_stages else ""
        )
    from bot.keyboards import manager_open_kb

    return manager_open_kb(app.id)


async def flush_manager_events(
    bot, *, application_id: str | None = None
) -> None:
    """Дослать сохранённые события; получатели пересчитываются по текущей заявке."""
    global _notification_lock
    from bot.storage import store
    from bot.crm_transactions import current_session

    if current_session() is not None:
        _queue_manager_events(store, current_session(), application_id=application_id)
        return

    if _notification_lock is None:
        _notification_lock = asyncio.Lock()
    async with _notification_lock:
        changed = False
        from bot.telegram_pace import pace_telegram_api

        for event in list(store.manager_notifications):
            if application_id and event.get("application_id") != application_id:
                continue
            app = store.applications.get(event.get("application_id") or "")
            if not app or app.status in store._TERMINAL_APP_STATUSES:
                store.manager_notifications.remove(event)
                changed = True
                continue
            recipients = manager_recipients_for_application(app)
            if not recipients:
                continue
            sent_to = set(event.get("sent_to") or [])
            pending = [mid for mid in recipients if mid not in sent_to]
            closed = False
            for manager_id in pending:
                try:
                    await pace_telegram_api()
                    current_app = store.applications.get(event.get("application_id") or "")
                    if not current_app or current_app.status in store._TERMINAL_APP_STATUSES:
                        closed = True
                        break
                    if manager_id not in manager_recipients_for_application(current_app):
                        continue
                    event_keyboard = _event_keyboard(event, app)
                    file_id = event.get("file_id")
                    from bot.ufs_file_ref import ufs_version_from_file_id

                    if file_id and ufs_version_from_file_id(str(file_id)):
                        from bot.file_download_token import signed_file_link_html

                        link_text = signed_file_link_html(
                            event.get("text") or "",
                            user_id=manager_id,
                            app_id=app.id,
                            file_id=str(file_id),
                            filename=str(event.get("file_name") or "файл"),
                        )
                        await bot.send_message(
                            manager_id,
                            link_text,
                            reply_markup=event_keyboard,
                        )
                    elif file_id:
                        caption = (event.get("text") or "").strip()[:1024] or None
                        if event.get("content_kind") == "photo":
                            await bot.send_photo(
                                manager_id,
                                file_id,
                                caption=caption,
                                reply_markup=event_keyboard,
                            )
                        else:
                            await bot.send_document(
                                manager_id,
                                file_id,
                                caption=caption,
                                reply_markup=event_keyboard,
                            )
                    else:
                        await bot.send_message(
                            manager_id,
                            event.get("text") or "",
                            reply_markup=event_keyboard,
                        )
                except Exception:
                    log.exception(
                        "manager event delivery failed key=%s manager=%s",
                        event.get("key"),
                        manager_id,
                    )
                    continue
                sent_to.add(manager_id)
                event["sent_to"] = sorted(sent_to)
                changed = True
                store.save()
            if closed:
                store.manager_notifications.remove(event)
                changed = True
                continue
            if all(mid in sent_to for mid in recipients):
                store.manager_notifications.remove(event)
                changed = True
        if changed:
            store.save()


def _queue_manager_events(store, db, *, application_id=None):
    from sqlalchemy import select
    from bot.notification_queue import NotificationJob, cancel_pending, enqueue

    for event in list(store.manager_notifications):
        app_id = event.get("application_id")
        if application_id and app_id != application_id:
            continue
        app = store.applications.get(app_id or "")
        prefix = "manager-event:" + event["id"] + ":"
        jobs = db.scalars(select(NotificationJob).where(NotificationJob.id.startswith(prefix))).all()
        recipients = set(manager_recipients_for_application(app)) & settings.manager_ids() if app else set()
        terminal = not app or app.status in store._TERMINAL_APP_STATUSES
        stale = [job.id for job in jobs if terminal or job.payload["chat_id"] not in recipients]
        cancel_pending(db, stale)
        if terminal:
            store.manager_notifications.remove(event)
            continue
        sent_to = set(event.get("sent_to") or [])
        for manager_id in recipients - sent_to:
            identifier = prefix + str(manager_id)
            job = db.get(NotificationJob, identifier)
            if job is not None and job.status == "delivered":
                sent_to.add(manager_id)
                continue
            if job is not None and job.status == "cancelled":
                # A manager can regain ownership before this event is delivered.
                from datetime import datetime, timezone

                job.status = "pending"
                job.available_at = datetime.now(timezone.utc)
                job.error_code = None
                job.cancelled_at = None
                job.lease_token = None
            enqueue(db, identifier, chat_id=manager_id, text=event.get("text") or "",
                    file_id=event.get("file_id"), content_kind=event.get("content_kind", "document"),
                    reply_markup=_event_keyboard(event, app),
                    application_id=app.id, required_role="manager",
                    sensitive=bool(event.get("file_id")),
                    file_name=event.get("file_name"))
        event["sent_to"] = sorted(sent_to)
        if recipients and recipients <= sent_to:
            store.manager_notifications.remove(event)
    store.save()
