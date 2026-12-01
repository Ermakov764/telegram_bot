"""Склеить несколько пачек файлов в одно обновление карточки диалога."""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from dataclasses import dataclass, field

from aiogram.types import Message

from bot.customer_chat_panel import compact_deliver_flash, refresh_customer_chat_panel

log = logging.getLogger("panel_coalesce")

DEBOUNCE_SEC = 1.15


@dataclass
class _Accum:
    sent: int = 0
    skipped: int = 0
    album_trim: str = ""
    anchor: Message | None = None


_buckets: dict[tuple[int, str], _Accum] = defaultdict(_Accum)
_tasks: dict[tuple[int, str], asyncio.Task] = {}


def _flush_key(key: tuple[int, str]) -> None:
    _buckets.pop(key, None)
    _tasks.pop(key, None)


async def _run_flush(key: tuple[int, str]) -> None:
    try:
        await asyncio.sleep(DEBOUNCE_SEC)
        acc = _buckets.get(key)
        if not acc or acc.anchor is None or acc.sent <= 0:
            _flush_key(key)
            return
        uid, app_id = key
        flash = compact_deliver_flash(
            app_id,
            sent=acc.sent,
            skipped=acc.skipped,
            album_trim=acc.album_trim,
        )
        await refresh_customer_chat_panel(
            acc.anchor,
            uid=uid,
            application_id=app_id,
            flash=flash,
            compact=True,
        )
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("panel coalesce flush %s", key)
    finally:
        _flush_key(key)


def schedule_panel_coalesce(
    anchor: Message,
    *,
    uid: int,
    application_id: str,
    sent: int,
    skipped: int,
    album_trim: str = "",
) -> None:
    if sent <= 0:
        return
    key = (uid, application_id)
    acc = _buckets[key]
    acc.sent += sent
    acc.skipped += skipped
    if album_trim and not acc.album_trim:
        acc.album_trim = album_trim
    acc.anchor = anchor
    task = _tasks.get(key)
    if task and not task.done():
        task.cancel()
    _tasks[key] = asyncio.create_task(_run_flush(key))