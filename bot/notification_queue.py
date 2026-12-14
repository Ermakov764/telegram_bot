"""Durable Telegram delivery with short row-locked claims and fenced leases."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import exists, or_, select, update
from sqlalchemy.orm import aliased
from bot.crm_core_models import NotificationDependency, NotificationJob
from aiogram.types import InlineKeyboardMarkup, ReplyKeyboardMarkup

from bot import crm_db
from bot.crm_transactions import current_session


def enqueue(db, identifier, *, chat_id, text, reply_markup=None, file_id=None, content_kind="document"):
    """Called in the same transaction as the business operation."""
    if db.get(NotificationJob, identifier) is not None:
        return
    payload = {"chat_id": chat_id, "text": text}
    if file_id:
        kind = "photo" if content_kind == "photo" else "document"
        payload = {"chat_id": chat_id, kind: file_id, "caption": text[:1024] or None,
                   "method": "send_" + kind}
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup.model_dump(mode="json", exclude_none=True)
    db.add(NotificationJob(id=identifier, payload=payload, status="pending", attempts=0,
                           available_at=datetime.now(timezone.utc)))
    db.flush()


def claim_one(*, lease_seconds=120):
    if current_session() is not None:
        raise RuntimeError("Notification delivery requires an independent transaction")
    now = datetime.now(timezone.utc)
    with crm_db.session() as db, db.begin():
        previous = aliased(NotificationJob)
        blocked = exists(select(NotificationDependency.job_id).join(
            previous, previous.id == NotificationDependency.previous_job_id,
        ).where(NotificationDependency.job_id == NotificationJob.id, previous.status != "delivered"))
        job = db.scalar(select(NotificationJob).where(
            ~blocked,
            NotificationJob.status.in_(["pending", "sending"]),
            NotificationJob.available_at <= now,
        ).order_by(NotificationJob.available_at, NotificationJob.id)
          .with_for_update(skip_locked=True).limit(1))
        if job is None:
            return None
        job.status = "sending"
        job.attempts += 1
        job.lease_token = uuid4().hex
        job.available_at = now + timedelta(seconds=lease_seconds)
        payload = dict(job.payload)
        dependency = db.get(NotificationDependency, job.id)
        if dependency:
            payload["message_id"] = db.get(NotificationJob, dependency.previous_job_id).message_id
        return job.id, job.lease_token, payload, job.attempts


def finish(identifier, token, *, message_id=None, error=None, attempts=1):
    now = datetime.now(timezone.utc)
    values = {"lease_token": None, "last_error": error}
    if error is None:
        values.update(status="delivered", delivered_at=now, message_id=message_id)
    else:
        values.update(status="pending", available_at=now + timedelta(seconds=min(3600, 2 ** min(attempts, 11))))
    with crm_db.session() as db, db.begin():
        result = db.execute(update(NotificationJob).where(
            NotificationJob.id == identifier, NotificationJob.status == "sending",
            NotificationJob.lease_token == token,
        ).values(**values))
        return result.rowcount == 1


def cancel_pending(db, identifiers):
    if identifiers:
        db.execute(update(NotificationJob).where(
            NotificationJob.id.in_(identifiers),
            or_(NotificationJob.status == "pending", NotificationJob.status == "sending"),
        ).values(status="cancelled", lease_token=None))


async def deliver_notifications(bot, *, limit=100):
    """Telegram timeouts are shorter than the claim lease; no SQL session spans I/O."""
    import asyncio
    import logging

    delivered = 0
    for _ in range(limit):
        claim = claim_one()
        if claim is None:
            break
        identifier, token, payload, attempts = claim
        try:
            markup = payload.get("reply_markup")
            if markup:
                model = InlineKeyboardMarkup if "inline_keyboard" in markup else ReplyKeyboardMarkup
                payload["reply_markup"] = model.model_validate(markup)
            method = payload.pop("method", "send_message")
            if method not in {"send_message", "send_photo", "send_document", "upsert_card"}:
                raise ValueError("Unsupported notification method")
            if method == "upsert_card":
                from bot.notification_cards import deliver_card

                sending = deliver_card(bot, payload)
            else:
                sending = getattr(bot, method)(**payload)
            result = await asyncio.wait_for(sending, timeout=45)
        except Exception as exc:
            logging.getLogger(__name__).warning("Notification delivery failed for %s", identifier, exc_info=True)
            finish(identifier, token, error=str(exc)[:1000], attempts=attempts)
        else:
            if finish(identifier, token, message_id=getattr(result, "message_id", None)):
                delivered += 1
    return delivered


async def send_or_enqueue(bot, identifier, chat_id, text, *, reply_markup=None):
    """Notification producers persist intent atomically; test adapters send directly."""
    db = current_session()
    if db is None:
        return await bot.send_message(chat_id, text, reply_markup=reply_markup)
    # Pending flags are cleared atomically by the producer. Separate business
    # occurrences must remain deliverable even if their text is identical.
    enqueue(db, identifier[:100] + ":" + uuid4().hex, chat_id=chat_id, text=text, reply_markup=reply_markup)
    return None


async def notification_delivery_loop(bot):
    import asyncio
    import logging

    while True:
        try:
            await deliver_notifications(bot)
        except Exception:
            logging.getLogger(__name__).exception("Notification queue worker failed")
        await asyncio.sleep(1)
