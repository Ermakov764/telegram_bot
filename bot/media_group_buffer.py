"""Склейка альбома Telegram (media_group) в один обработчик."""

from __future__ import annotations

import asyncio
import logging
from contextvars import Context, ContextVar
from contextlib import contextmanager
from collections import defaultdict
from collections.abc import Awaitable, Callable

from aiogram.types import Message

log = logging.getLogger("media_group")

# (chat_id, media_group_id) -> накопленные сообщения
_buckets: dict[tuple[int, str], list[Message]] = defaultdict(list)
_tasks: dict[tuple[int, str], asyncio.Task] = {}

_durable_batches = ContextVar("durable_media_batches", default=None)


@contextmanager
def durable_media_batches():
    """Keep inbox attachment processing inside the transaction that acknowledges it."""
    batches = []
    token = _durable_batches.set(batches)
    try:
        yield batches
    finally:
        _durable_batches.reset(token)


DEBOUNCE_SEC = 0.85


async def _flush(
    key: tuple[int, str],
    on_batch: Callable[[list[Message]], Awaitable[None]],
) -> None:
    try:
        await asyncio.sleep(DEBOUNCE_SEC)
        batch = _buckets.pop(key, [])
        _tasks.pop(key, None)
        if not batch:
            return
        batch.sort(key=lambda m: m.message_id)
        try:
            from bot.crm_unit_of_work import transaction

            async with transaction():
                await on_batch(batch)
        except Exception:
            log.exception("media_group on_batch failed key=%s", key)
            try:
                await batch[-1].answer(
                    "Не удалось обработать альбом. Отправьте файлы по одному или через минуту."
                )
            except Exception:
                log.exception("media_group user notify failed key=%s", key)
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("media_group flush failed key=%s", key)


def schedule_media_group(
    message: Message,
    on_batch: Callable[[list[Message]], Awaitable[None]],
) -> None:
    batches = _durable_batches.get()
    if batches is not None:
        batches.append((on_batch, [message]))
        return
    gid = message.media_group_id
    if not gid:
        return
    chat_id = message.chat.id
    key = (chat_id, gid)
    _buckets[key].append(message)
    task = _tasks.get(key)
    if task and not task.done():
        task.cancel()
    _tasks[key] = asyncio.create_task(_flush(key, on_batch), context=Context())