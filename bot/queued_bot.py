"""Telegram facade for background producers.

Inside a CRM transaction each call becomes a durable notification job written in that same
transaction, so the business change and its notification commit together. The notification
worker performs the network call after commit, outside the CRM lock. Outside a transaction
every call is delegated to the real bot.
"""
from __future__ import annotations

from typing import Any
from uuid import uuid4

from bot.crm_transactions import current_session


class QueuedBot:
    def __init__(self, bot: Any):
        self._bot = bot

    def __getattr__(self, name):
        if current_session() is not None:
            raise RuntimeError(f"Telegram method {name} is not queued; call it outside the CRM transaction")
        return getattr(self._bot, name)

    async def send_message(self, chat_id, text, *, reply_markup=None,
                           application_id=None, order_id=None, required_role=None,
                           assignment_version=None, sensitive=False, **kwargs):
        db = current_session()
        if db is None:
            return await self._bot.send_message(chat_id, text, reply_markup=reply_markup, **kwargs)
        _enqueue(db, chat_id=chat_id, text=text, reply_markup=reply_markup,
                 application_id=application_id, order_id=order_id,
                 required_role=required_role, assignment_version=assignment_version,
                 sensitive=sensitive)
        return None

    async def send_document(self, chat_id=None, document=None, *, caption=None, reply_markup=None,
                            application_id=None, order_id=None, required_role=None,
                            assignment_version=None, sensitive=False, **kwargs):
        db = current_session()
        if db is None:
            return await self._bot.send_document(
                chat_id, document, caption=caption, reply_markup=reply_markup, **kwargs
            )
        _enqueue(db, chat_id=chat_id, text=caption or "", reply_markup=reply_markup,
                 file_id=document, content_kind="document",
                 application_id=application_id, order_id=order_id,
                 required_role=required_role, assignment_version=assignment_version,
                 sensitive=sensitive)
        return None

    async def send_photo(self, chat_id=None, photo=None, *, caption=None, reply_markup=None,
                         application_id=None, order_id=None, required_role=None,
                         assignment_version=None, sensitive=False, **kwargs):
        db = current_session()
        if db is None:
            return await self._bot.send_photo(
                chat_id, photo, caption=caption, reply_markup=reply_markup, **kwargs
            )
        _enqueue(db, chat_id=chat_id, text=caption or "", reply_markup=reply_markup,
                 file_id=photo, content_kind="photo",
                 application_id=application_id, order_id=order_id,
                 required_role=required_role, assignment_version=assignment_version,
                 sensitive=sensitive)
        return None

    async def edit_message_text(self, text, *, chat_id, message_id, reply_markup=None,
                                application_id=None, order_id=None, required_role=None,
                                assignment_version=None, sensitive=False, **kwargs):
        db = current_session()
        if db is None:
            return await self._bot.edit_message_text(
                text, chat_id=chat_id, message_id=message_id, reply_markup=reply_markup, **kwargs
            )
        _enqueue_edit(db, chat_id=chat_id, message_id=message_id, text=text, reply_markup=reply_markup,
                      application_id=application_id, order_id=order_id,
                      required_role=required_role, assignment_version=assignment_version,
                      sensitive=sensitive)
        return None


def access_context(bot, *, application_id=None, order_id=None, required_role=None,
                   assignment_version=None, sensitive=False) -> dict:
    """Access metadata for a durable job; empty for a direct aiogram send.

    The shared notify helpers are called both from background producers (with a
    ``QueuedBot`` inside a CRM transaction) and from interactive handlers (with
    a real aiogram ``Bot``). The metadata must reach the queue in the first case
    and must not leak into Telegram API kwargs in the second.
    """
    if not isinstance(bot, QueuedBot):
        return {}
    return {
        "application_id": application_id,
        "order_id": order_id,
        "required_role": required_role,
        "assignment_version": assignment_version,
        "sensitive": sensitive,
    }


def _enqueue(db, **fields) -> None:
    from bot.notification_queue import enqueue

    enqueue(db, "bg:" + uuid4().hex, **fields)


def _enqueue_edit(db, *, chat_id, message_id, text, reply_markup,
                  application_id=None, order_id=None, required_role=None,
                  assignment_version=None, sensitive=False) -> None:
    from bot.notification_queue import NotificationJob, enqueue

    identifier = "bg-edit:" + uuid4().hex
    enqueue(db, identifier, chat_id=chat_id, text=text, reply_markup=reply_markup,
            application_id=application_id, order_id=order_id,
            required_role=required_role, assignment_version=assignment_version,
            sensitive=sensitive)
    job = db.get(NotificationJob, identifier)
    job.payload = {**job.payload, "method": "upsert_card", "message_id": message_id}
    db.flush()
