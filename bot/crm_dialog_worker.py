"""CRM-owned dialog execution and background producers.

One worker consumes the inbox in order. Dialog state, business changes and completion
commit in one CRM transaction. Telegram polling never loads this module.
"""
import asyncio
import logging
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from aiogram import Dispatcher
from aiogram.types import Update
from sqlalchemy import exists, select, text
from sqlalchemy.orm import aliased

from bot import crm_db
from bot.bot_client import bot_session
from bot.config import settings
from bot.crm_transactions import current_session
from bot.crm_service_models import ProcessedUpdate
from bot.crm_unit_of_work import transaction
from bot.dialog_storage import DialogStorage
from bot.media_group_buffer import durable_media_batches
from bot.telegram_inbox_models import TelegramInbox

log = logging.getLogger(__name__)
WORKER_LOCK = 718420032
MAX_ATTEMPTS = 8


def next_update(db, bot_id: int):
    previous = aliased(TelegramInbox)
    earlier_pending = exists().where(
        previous.bot_id == TelegramInbox.bot_id,
        previous.actor_id == TelegramInbox.actor_id,
        previous.status == "pending",
        previous.update_id < TelegramInbox.update_id,
    )
    return db.scalar(select(TelegramInbox).where(
        TelegramInbox.bot_id == bot_id,
        TelegramInbox.status == "pending",
        TelegramInbox.available_at <= datetime.now(timezone.utc),
        ~earlier_pending,
    ).order_by(TelegramInbox.update_id).limit(1).with_for_update())


def _media_group_id(payload: dict | None) -> str | None:
    """Media-group id of a message update (Telegram albums), if present."""
    message = (payload or {}).get("message") or {}
    value = message.get("media_group_id")
    return str(value) if value else None


def sibling_album_updates(db, bot_id: int, actor_id: int, after_update_id: int,
                          media_group_id: str) -> list:
    """Pending members of the same Telegram album after the lead update."""
    now = datetime.now(timezone.utc)
    rows = db.scalars(select(TelegramInbox).where(
        TelegramInbox.bot_id == bot_id,
        TelegramInbox.actor_id == actor_id,
        TelegramInbox.status == "pending",
        TelegramInbox.available_at <= now,
        TelegramInbox.update_id > after_update_id,
    ).order_by(TelegramInbox.update_id).with_for_update()).all()
    return [row for row in rows if _media_group_id(row.payload or {}) == media_group_id]


def inbox_has_work(bot_id: int) -> bool:
    """Cheap poll: is any inbox event due? Avoids loading the whole CRM state."""
    with crm_db.independent_session() as db:
        return db.scalar(select(TelegramInbox.update_id).where(
            TelegramInbox.bot_id == bot_id,
            TelegramInbox.status == "pending",
            TelegramInbox.available_at <= datetime.now(timezone.utc),
        ).limit(1)) is not None


def record_failure(bot_id: int, update_id: int, error: Exception) -> None:
    with crm_db.independent_session() as db, db.begin():
        row = db.get(TelegramInbox, (bot_id, update_id), with_for_update=True)
        if row is None or row.status != "pending":
            return
        row.attempts += 1
        row.last_error = type(error).__name__[:100]
        row.available_at = datetime.now(timezone.utc) + timedelta(seconds=min(2 ** row.attempts, 300))
        if row.attempts >= MAX_ATTEMPTS:
            row.status = "dead"
            log.error("Telegram inbox exhausted retries: bot=%s update=%s", bot_id, update_id)


async def process_next(dispatcher: Dispatcher, bot) -> bool:
    if not inbox_has_work(bot.id):
        return False
    update_ids: list[int] = []
    try:
        async with transaction() as work:
            db = current_session()
            lead = next_update(db, bot.id)
            if lead is None:
                return False
            rows = [lead]
            group_id = _media_group_id(lead.payload or {})
            if group_id:
                rows.extend(sibling_album_updates(
                    db, bot.id, lead.actor_id, lead.update_id, group_id,
                ))
            update_ids = [row.update_id for row in rows]
            # The previous single-bot deployment may have committed this update just
            # before polling was stopped. Preserve its dedupe marker during cutover.
            if db.get(ProcessedUpdate, lead.update_id) is None:
                with durable_media_batches() as batches:
                    for row in rows:
                        update = Update.model_validate(row.payload, context={"bot": bot})
                        await dispatcher.feed_update(bot, update)
                    for handler, messages in batches:
                        await handler(messages)
            if work.rollback_only:
                raise RuntimeError("Dialog transaction was marked for rollback")
            now = datetime.now(timezone.utc)
            for row in rows:
                row.status = "done"
                row.completed_at = now
                row.last_error = None
        return True
    except Exception as error:
        if not update_ids:
            raise
        record_failure(bot.id, update_ids[0], error)
        log.error("CRM dialog failed: update=%s error=%s", update_ids[0], type(error).__name__)
        return True


@contextmanager
def worker_lock():
    # Dedicated session lock prevents two workers from interleaving FSM dialogs.
    # It is independent of the CRM transaction lock and never acquired by API requests.
    with crm_db.independent_session() as db:
        if not db.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": WORKER_LOCK}):
            raise RuntimeError("Another CRM dialog worker is already running")
        try:
            yield db
        finally:
            db.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": WORKER_LOCK})


async def consume(dispatcher, bot, lock_db):
    while True:
        # Losing the dedicated lock connection must stop this worker. Continuing after
        # reconnect could overlap a replacement worker which already acquired the lock.
        lock_db.execute(text("SELECT 1"))
        try:
            handled = await process_next(dispatcher, bot)
            if not handled:
                await asyncio.sleep(0.5)
        except Exception as error:
            log.error("CRM inbox unavailable: %s", type(error).__name__)
            await asyncio.sleep(3)


async def run() -> None:
    # CRM handlers use the local domain services even when the shared .env contains
    # the transport's API URL.
    settings.crm_api_base_url = ""
    from bot.ngrok_url import apply_ngrok_public_url
    from bot.executor_notify import notification_producer_loop
    from bot.order_reminders import reminder_loop
    from bot.handlers import routers
    from bot.fsm_storage import build_fsm_storage

    apply_ngrok_public_url()
    crm_db.init_crm_db()
    previous = build_fsm_storage() if settings.redis_url else None
    dispatcher = Dispatcher(storage=DialogStorage(previous))
    for router in routers:
        dispatcher.include_router(router)
    try:
        with worker_lock() as lock_db:
            async with bot_session(settings.bot_token) as bot:
                settings.bot_username = (await bot.get_me()).username or ""
                async with asyncio.TaskGroup() as tasks:
                    tasks.create_task(reminder_loop(bot))
                    tasks.create_task(notification_producer_loop(bot))
                    tasks.create_task(consume(dispatcher, bot, lock_db))
    finally:
        await dispatcher.storage.close()


def main():
    from bot.observability import configure_logging

    configure_logging()
    asyncio.run(run())


if __name__ == "__main__":
    main()
