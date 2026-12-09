"""Per-application asyncio locks shared across API entry points (audit CRM-07)."""
from __future__ import annotations

import asyncio

_locks: dict[str, asyncio.Lock] = {}


def application_lock(application_id: str) -> asyncio.Lock:
    return _locks.setdefault(application_id, asyncio.Lock())