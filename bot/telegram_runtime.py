"""Telegram polling transport. No CRM state, transactions or business handlers are loaded."""
import asyncio
import logging

from aiogram import Bot
from aiogram.exceptions import TelegramNetworkError, TelegramRetryAfter, TelegramServerError

from bot.crm_client import CRMClient, CRMError
from bot.telegram_protocol import ALLOWED_UPDATES, update_actor

log = logging.getLogger(__name__)


async def forward_update(client: CRMClient, bot_id: int, update) -> None:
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
            return
        except CRMError as error:
            # Even a configuration error must not acknowledge and discard user input.
            log.error("CRM ingress unavailable; update retained: code=%s update_id=%s", error.code, update.update_id)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)


async def run_polling(bot: Bot, client: CRMClient) -> None:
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
        for update in updates:
            await forward_update(client, bot.id, update)
            # Telegram acknowledges only on the NEXT getUpdates request. If the process
            # dies before it, CRM replays the persisted event by (bot_id, update_id).
            offset = update.update_id + 1
