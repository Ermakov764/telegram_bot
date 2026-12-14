"""Ordered card updates, preserving Telegram message identity across retries."""
from types import SimpleNamespace
from uuid import uuid4

from aiogram.exceptions import TelegramBadRequest

from bot.crm_core_models import NotificationDependency, NotificationJob
from bot.notification_queue import enqueue


def enqueue_card(db, metadata, *, key, chat_id, text, reply_markup=None,
                 application_id=None, order_id=None, required_role=None,
                 assignment_version=None, sensitive=False):
    previous_id = metadata.get(key + "_job")
    previous = db.get(NotificationJob, previous_id) if previous_id else None
    if previous and previous.message_id:
        metadata[key + "_mid"] = previous.message_id
    markup = reply_markup.model_dump(mode="json", exclude_none=True) if reply_markup else None
    if previous and previous.status != "cancelled" and previous.payload.get("text") == text and previous.payload.get("reply_markup") == markup:
        return previous.id
    identifier = "card:" + uuid4().hex
    enqueue(db, identifier, chat_id=chat_id, text=text, reply_markup=reply_markup,
            application_id=application_id, order_id=order_id,
            required_role=required_role, assignment_version=assignment_version,
            sensitive=sensitive)
    job = db.get(NotificationJob, identifier)
    job.payload = {**job.payload, "method": "upsert_card", "message_id": metadata.get(key + "_mid")}
    if previous and previous.status != "cancelled":
        db.add(NotificationDependency(job_id=identifier, previous_job_id=previous.id))
    metadata[key + "_job"] = identifier
    db.flush()
    return identifier


async def deliver_card(bot, payload):
    message_id = payload.pop("message_id", None)
    if message_id:
        try:
            await bot.edit_message_text(**payload, message_id=message_id)
            return SimpleNamespace(message_id=message_id)
        except TelegramBadRequest as exc:
            reason = str(exc).lower()
            if "message is not modified" in reason:
                return SimpleNamespace(message_id=message_id)
            if "message to edit not found" not in reason and "message can't be edited" not in reason:
                raise
    return await bot.send_message(**payload)
