"""Shared rolling-window send quota and attachment limits."""
from collections import defaultdict, deque
import time

from bot.config import settings


class SendQuota:
    def __init__(self):
        self._events: dict[int, deque[float]] = defaultdict(deque)

    def _active_events(self, user_id: int, now: float) -> deque[float]:
        events = self._events[user_id]
        while events and now - events[0] > 60.0:
            events.popleft()
        return events

    def remaining(self, user_id: int) -> int:
        events = self._active_events(user_id, time.monotonic())
        return max(0, settings.customer_max_sends_per_minute - len(events))

    def check(self, user_id: int, cost: int) -> tuple[bool, str]:
        if cost < 1:
            return True, ""
        events = self._active_events(user_id, time.monotonic())
        limit = settings.customer_max_sends_per_minute
        if len(events) + cost > limit:
            remaining = max(0, limit - len(events))
            return False, (
                f"⏳ Слишком много отправок подряд.\n"
                f"Лимит: <b>{limit}</b> сообщений/файлов в минуту "
                f"(защита от блокировки бота Telegram).\n"
                f"Сейчас можно ещё: <b>{remaining}</b>. Подождите ~минуту."
            )
        return True, ""

    def consume(self, user_id: int, cost: int = 1) -> None:
        if cost < 1:
            return
        now = time.monotonic()
        events = self._active_events(user_id, now)
        events.extend([now] * cost)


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
