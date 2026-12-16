"""Telegram polling transport. No CRM state, transactions or business handlers are loaded."""
import asyncio
import logging
from time import monotonic

from aiogram import Bot
from aiogram.exceptions import TelegramNetworkError, TelegramRetryAfter, TelegramServerError

from .health import Health
from .client import IngressClient, CRMError
from .protocol import ALLOWED_UPDATES, update_actor

log = logging.getLogger(__name__)


async def forward_update(client: IngressClient, bot_id: int, update, health: Health | None = None) -> None:
    payload = update.model_dump(mode="json", by_alias=True, exclude_none=True)
    actor = update_actor(payload)
    if actor is None:
        log.info("Unsupported Telegram update skipped", extra={"update_id": update.update_id})
        return
    delay = 1
    while True:
        try:
            result = await client.ingest_update(actor, bot_id, payload)
            if not result or result.get("accepted") is not True:
                raise CRMError(502, "ingress_not_accepted", "CRM did not confirm persistence", None)
            if health is not None:
                health.crm_available = True
            return
        except CRMError as error:
            if health is not None:
                health.crm_available = False
            # Even a configuration error must not acknowledge and discard user input.
            log.error("CRM ingress unavailable; update retained: code=%s update_id=%s", error.code, update.update_id)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)


async def run_polling(bot: Bot, client: IngressClient, health: Health | None = None) -> None:
    offset = None
    while True:
        try:
            updates = await bot.get_updates(offset=offset, timeout=30, allowed_updates=list(ALLOWED_UPDATES))
        except TelegramRetryAfter as error:
            await asyncio.sleep(error.retry_after)
            continue
        except (TelegramNetworkError, TelegramServerError):
            log.warning("Telegram polling unavailable; retrying")
            await asyncio.sleep(3)
            continue
        if health is not None:
            health.last_poll = monotonic()
        for update in updates:
            await forward_update(client, bot.id, update, health)
            # Telegram acknowledges only on the NEXT getUpdates request. If the process
            # dies before it, CRM replays the persisted event by (bot_id, update_id).
            offset = update.update_id + 1
