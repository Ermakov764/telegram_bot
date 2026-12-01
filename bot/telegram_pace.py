"""Пауза между исходящими вызовами Bot API (снижение 429 Flood control)."""

from __future__ import annotations

import asyncio
import time

from bot.config import settings

_lock = asyncio.Lock()
_last_send_at = 0.0


async def pace_telegram_api() -> None:
    gap = max(0.02, settings.customer_api_pace_ms / 1000.0)
    global _last_send_at
    async with _lock:
        now = time.monotonic()
        delay = _last_send_at + gap - now
        if delay > 0:
            await asyncio.sleep(delay)
        _last_send_at = time.monotonic()