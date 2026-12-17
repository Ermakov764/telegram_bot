"""Уведомления и счётчики исполнителя, отдельно от чата заказчика."""
from __future__ import annotations

import logging
from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from bot.formatting import escape_html
from bot.menu_kb import main_menu_for_user
from bot.notification_queue import send_or_enqueue
from bot.storage import store
from bot.webapp_auth import is_executor

log = logging.getLogger(__name__)
# Не заменять клавиатуру выхода во время диалога или сдачи работы.
active_executor_sessions: set[int] = set()


async def refresh_executor_menu(bot: Bot, executor_id: int) -> None:
    if not is_executor(executor_id) or executor_id in active_executor_sessions:
        return
    try:
        from uuid import uuid4

        await send_or_enqueue(bot, "executor-menu:" + uuid4().hex, executor_id, "Меню исполнителя", reply_markup=main_menu_for_user(executor_id), required_role="executor")
    except Exception:
        log.exception("Executor menu refresh failed")


async def notify_executor_messages(bot: Bot, executor_id: int) -> None:
    if not is_executor(executor_id):
        return
    rows = store.executor_unread_messages(executor_id)
    groups: dict[str, list[dict]] = {}
    attempted = False
    for row in rows:
        groups.setdefault(row["order_id"], []).append(row)
    for order_id, messages in groups.items():
        if not any(not r.get("executor_notified") for r in messages):
            continue
        attempted = True
        order = store.orders.get(order_id)
        if not order or order.executor_telegram_id != executor_id:
            continue
        last = messages[-1]
        preview = (last.get("text") or ("📎 Вложение" if last.get("attachment") else ""))[:160]
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="📜 Переписка", callback_data=f"exec:hist:{order_id}:0"), InlineKeyboardButton(text="📂 Открыть заказ", callback_data=f"exec:order:{order_id}")]])
        title = f"{len(messages)} новых сообщений" if len(messages) > 1 else "Новое сообщение от менеджера"
        text = f"📬 <b>{title}</b>\nЗаказ <code>{order_id[:8]}</code>\n{escape_html(order.work_type_name)} — {escape_html(order.topic[:90])}\n\n{escape_html(preview)}"
        from bot.crm_transactions import current_session

        if current_session() is not None:
            _queue_executor_card(current_session(), order, executor_id, messages, text, kb)
            continue
        try:
            sent = None
            if order.executor_notice_message_id:
                try:
                    await bot.edit_message_text(text, chat_id=executor_id, message_id=order.executor_notice_message_id, reply_markup=kb)
                except Exception:
                    order.executor_notice_message_id = None
            if not order.executor_notice_message_id:
                sent = await bot.send_message(executor_id, text, reply_markup=kb)
                order.executor_notice_message_id = getattr(sent, "message_id", None)
        except Exception:
            log.exception("Executor message notification failed")
            continue
        for row in messages:
            row["executor_notified"] = True
        if order.executor_notice_message_id:
            messages[-1]["notification_message_id"] = order.executor_notice_message_id
        store.save()
    if attempted:
        await refresh_executor_menu(bot, executor_id)


_manager_notification_lock = None


async def retry_manager_notifications(bot: Bot, *, data_store=None) -> None:
    """Повторяет сохранённые уведомления; сообщения уже доступны в панели."""
    import asyncio
    global _manager_notification_lock
    data_store = data_store or store
    if _manager_notification_lock is None:
        _manager_notification_lock = asyncio.Lock()
    async with _manager_notification_lock:
        groups = {}
        for row in data_store.executor_messages:
            for manager_id in row.get("manager_notification_pending", []):
                groups.setdefault((row.get("order_id"), manager_id), []).append(row)
        for (order_id, manager_id), rows in groups.items():
            if not order_id:
                continue
            order = data_store.orders.get(order_id)
            try:
                await send_or_enqueue(bot, "manager-chat:" + str(manager_id) + ":" + str(rows[-1].get("msg_id") or rows[-1].get("id") or order_id), manager_id, f"💬 Новое сообщение исполнителя по заказу <code>{escape_html(order_id[:8])}</code>. Откройте чат исполнителя в панели.",
                                      application_id=order.application_id if order else None,
                                      order_id=order_id, required_role="manager")
            except Exception:
                log.warning("Manager notification failed for order %s", order_id, exc_info=True)
                continue
            for row in rows:
                row["manager_notification_pending"] = [x for x in row.get("manager_notification_pending", []) if x != manager_id]
            data_store.save()


_work_notification_lock = None


async def retry_work_notifications(bot: Bot, *, data_store=None) -> None:
    import asyncio
    global _work_notification_lock
    if _work_notification_lock is None:
        _work_notification_lock = asyncio.Lock()
    async with _work_notification_lock:
        await _retry_work_notifications_locked(bot, data_store=data_store)


async def _retry_work_notifications_locked(bot: Bot, *, data_store=None) -> None:
    from bot.config import settings
    from aiogram.types import WebAppInfo
    st = data_store or store
    for row in st.work_submissions:
        order = st.orders.get(row.get("order_id"))
        if not order:
            continue
        if row.get("manager_notice_pending") and order.manager_telegram_id:
            if order.manager_telegram_id == row.get("executor_id"):
                row["manager_notice_pending"] = False
                st.save()
            else:
                await _send_submission_manager_notice(bot, st, order, row, settings, WebAppInfo)
        if row.get("executor_review_notice_pending") and row.get("executor_id"):
            label = "принята менеджером" if row.get("status") == "accepted" else "возвращена на доработку"
            comment = escape_html((row.get("review_comment") or "")[:1500])
            text = f"📋 Заказ <code>{escape_html(order.id[:8])}</code>: версия {row.get('version')} {label}." + (f"\n\n{comment}" if comment else "")
            kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="📂 Открыть заказ", callback_data=f"exec:order:{order.id}")]])
            try:
                await send_or_enqueue(bot, f"review:{order.id}:{row.get('version')}:{row.get('status')}:{row.get('reviewed_at')}", row["executor_id"], text, reply_markup=kb,
                                      application_id=order.application_id, order_id=order.id,
                                      required_role="executor",
                                      assignment_version=order.assignment_version)
                reviews = row.get("file_reviews") or {}
                notes = []
                for idx, review in reviews.items():
                    note = (review.get("note") or "").strip()
                    if not note:
                        continue
                    try:
                        file_index = int(idx)
                        name = (row.get("files") or [{}])[file_index].get("name") or "Файл"
                    except (ValueError, IndexError):
                        name = "Файл"
                    notes.append(f"• {escape_html(name)}: {escape_html(note[:3500])}")
                if notes:
                    chunk = "📝 <b>Замечания по файлам</b>\n\n" + "\n".join(notes)
                    while chunk:
                        part, chunk = chunk[:4000], chunk[4000:]
                        await send_or_enqueue(bot, f"review-notes:{order.id}:{row.get('version')}:{len(chunk)}", row["executor_id"], part,
                                              application_id=order.application_id, order_id=order.id,
                                              required_role="executor",
                                              assignment_version=order.assignment_version)
                row["executor_review_notice_pending"] = False
                st.save()
                if st is store:
                    await refresh_executor_menu(bot, row["executor_id"])
            except Exception:
                log.exception("Review notification failed")


async def _send_submission_manager_notice(bot, st, order, row, settings, WebAppInfo):
    names = "\n".join("• " + escape_html((item.get("name") or "Файл")[:40]) for item in row.get("files", [])[:10])
    comment = escape_html((row.get("comment") or "")[:200])
    text = f"📥 Исполнитель сдал работу · заказ <code>{escape_html(order.id[:8])}</code>\nВерсия {row.get('version')} · файлов: {len(row.get('files', []))}\n{names}" + (f"\nКомментарий: {comment}" if comment else "")
    url = (settings.webapp_public_url or "").strip()
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="📱 Открыть панель", web_app=WebAppInfo(url=url))]]) if url.startswith("https://") else None
    try:
        await send_or_enqueue(bot, f"submission:{order.id}:{row.get('version')}", order.manager_telegram_id, text, reply_markup=kb,
                              application_id=order.application_id, order_id=order.id,
                              required_role="manager")
        row["manager_notice_pending"] = False
        st.save()
    except Exception:
        log.exception("Submission notification failed")


_revision_notification_lock = None


async def retry_revision_notifications(bot: Bot, *, data_store=None) -> None:
    import asyncio
    global _revision_notification_lock
    if _revision_notification_lock is None:
        _revision_notification_lock = asyncio.Lock()
    st = data_store or store
    async with _revision_notification_lock:
        for order in list(st.orders.values()):
            for event in order.revision_events:
                for key, uid, text in (
                    ("manager_pending", order.manager_telegram_id, f"✏️ Заказчик запросил правки по заказу <code>{escape_html(order.id[:8])}</code>. Уточните детали у заказчика и передайте их исполнителю."),
                    ("executor_pending", event.get("executor_id", order.executor_telegram_id), f"✏️ По заказу <code>{escape_html(order.id[:8])}</code> запрошены правки. Менеджер уточнит детали в переписке."),
                ):
                    if not event.get(key) or not uid:
                        continue
                    keyboard = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="📂 Открыть заказ", callback_data=f"exec:order:{order.id}")]]) if key == "executor_pending" else None
                    try:
                        is_executor_event = key == "executor_pending"
                        await send_or_enqueue(bot, f"revision:{order.id}:{event.get('id') or event.get('created_at')}:{key}", uid, text, reply_markup=keyboard,
                                              application_id=order.application_id, order_id=order.id,
                                              required_role="executor" if is_executor_event else "manager",
                                              assignment_version=order.assignment_version if is_executor_event else None)
                        event[key] = False
                        st.save()
                    except Exception:
                        log.exception("Customer revision notification failed")


async def retry_stage_notifications(bot: Bot, *, data_store=None) -> None:
    st = data_store or store
    for order in list(st.orders.values()):
        app = st.applications.get(order.application_id)
        if not app or not app.payment_stages or not order.executor_telegram_id:
            continue
        stage = app.payment_stages[app.current_stage]
        if not stage.get("executor_notice_pending") or order.status != "in_progress":
            continue
        text = (f"✅ Оплата подтверждена. Приступайте к части {app.current_stage + 1} "
                f"из {len(app.payment_stages)} по заказу <code>{escape_html(order.id[:8])}</code>.\n\n"
                f"{escape_html(stage['description'])}")
        try:
            await send_or_enqueue(bot, f"stage-start:{app.id}:{app.current_stage}:{order.assignment_version}", order.executor_telegram_id, text,
                                  application_id=app.id, order_id=order.id,
                                  required_role="executor",
                                  assignment_version=order.assignment_version)
            stage["executor_notice_pending"] = False
            st.save()
        except Exception:
            log.exception("Stage notification failed for order %s", order.id[:8])


async def notification_producer_loop(telegram_bot: Bot) -> None:
    import asyncio
    while True:
        try:
            from bot.crm_unit_of_work import transaction
            from bot.queued_bot import QueuedBot

            async with transaction():
                bot = QueuedBot(telegram_bot)
                from bot.analytics_delivery import deliver_pending

                deliver_pending()
                await retry_stage_notifications(bot)
                from bot.manager_stage_specs import notify_stage_specs
                await notify_stage_specs(bot)
                from bot.manager_outbox_delivery import flush_outbox
                for application in list(store.applications.values()):
                    if application.manager_panel.get("outbox"):
                        await flush_outbox(store, application, bot)
                from bot.customer_feed import refresh_customer_feed
                customer_ids = {app.customer_telegram_id for app in store.applications.values()}
                for customer_id in customer_ids:
                    await refresh_customer_feed(bot, store, customer_id)
                await retry_manager_notifications(bot)
                from bot.manager_delivery import flush_manager_events
                await flush_manager_events(bot)
                await retry_work_notifications(bot)
                await retry_revision_notifications(bot)
                from bot.executor_offers import notify_pending_offers
                await notify_pending_offers(bot, [row for row in store.executor_offers if row.get("status") == "pending" and not row.get("notified_at")])
                executor_ids = {o.executor_telegram_id for o in store.orders.values() if o.executor_telegram_id}
                for executor_id in executor_ids:
                    await notify_executor_messages(bot, executor_id)
        except Exception:
            log.exception("Notification retry loop failed")
        await asyncio.sleep(60)


async def notification_retry_loop(bot: Bot) -> None:
    import asyncio
    from bot.crm_unit_of_work import PostgresStore
    from bot.notification_queue import notification_delivery_loop

    if not isinstance(store, PostgresStore):
        await notification_producer_loop(bot)
        return
    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(notification_producer_loop(bot))
        tasks.create_task(notification_delivery_loop(bot))



def _queue_executor_card(db, order, executor_id, messages, text, keyboard):
    from bot.notification_cards import enqueue_card
    from bot.notification_queue import NotificationJob, cancel_pending

    metadata = order.executor_notice_delivery
    assignment = [executor_id, order.assignment_version]
    if metadata.get("assignment") != assignment:
        previous = metadata.get("notice_job")
        if previous:
            cancel_pending(db, [previous])
        metadata.clear()
        metadata["assignment"] = assignment
        metadata["notice_mid"] = order.executor_notice_message_id
    identifier = enqueue_card(db, metadata, key="notice", chat_id=executor_id,
                              text=text, reply_markup=keyboard,
                              application_id=order.application_id, order_id=order.id,
                              required_role="executor",
                              assignment_version=order.assignment_version)
    job = db.get(NotificationJob, identifier)
    if job.status == "delivered":
        order.executor_notice_message_id = job.message_id
        for row in messages:
            row["executor_notified"] = True
        messages[-1]["notification_message_id"] = job.message_id
    store.save()
