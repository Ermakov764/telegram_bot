"""Лимиты исходящей переписки исполнителя (защита от флуда и 429 у Telegram)."""

from __future__ import annotations

import time
from collections import defaultdict, deque

from bot.config import settings

_WINDOW_SEC = 60.0
_events: dict[int, deque[float]] = defaultdict(deque)


def _prune(d: deque[float], now: float) -> None:
    while d and now - d[0] > _WINDOW_SEC:
        d.popleft()


def quota_remaining(user_id: int) -> int:
    now = time.monotonic()
    d = _events[user_id]
    _prune(d, now)
    return max(0, settings.customer_max_sends_per_minute - len(d))


def check_executor_send_quota(
    user_id: int, cost: int
) -> tuple[bool, str]:
    """cost = число исходящих доставок (вложение или текст)."""
    if cost < 1:
        return True, ""
    now = time.monotonic()
    d = _events[user_id]
    _prune(d, now)
    limit = settings.customer_max_sends_per_minute
    if len(d) + cost > limit:
        rest = max(0, limit - len(d))
        return (
            False,
            f"⏳ Слишком много отправок подряд.\n"
            f"Лимит: <b>{limit}</b> сообщений/файлов в минуту "
            f"(защита от блокировки бота Telegram).\n"
            f"Сейчас можно ещё: <b>{rest}</b>. Подождите ~минуту.",
        )
    return True, ""


def consume_executor_send_quota(user_id: int, cost: int = 1) -> None:
    if cost < 1:
        return
    now = time.monotonic()
    d = _events[user_id]
    _prune(d, now)
    for _ in range(cost):
        d.append(now)


def attachment_too_large(file_size: int | None) -> bool:
    if not file_size:
        return False
    max_bytes = settings.customer_max_file_mb * 1024 * 1024
    return file_size > max_bytes


def album_cap_message(cap: int, total: int) -> str:
    return (
        f"\n<i>В альбоме {total} шт. — принято первые {cap}. "
        f"Остальное можно дослать через минуту.</i>"
    )