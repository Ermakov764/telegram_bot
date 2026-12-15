"""Notification Service worker: delivers durable jobs to Telegram outside CRM transactions.

Producers in the Telegram and CRM processes only write jobs. This process performs the
network calls. Several workers may run at once: claims use row locks and fenced leases.
"""
import asyncio
import logging

from bot.bot_client import bot_session
from bot.config import settings

log = logging.getLogger("notification_worker")


async def run() -> None:
    from bot.crm_db import init_crm_db
    from bot.notification_queue import notification_delivery_loop

    init_crm_db()
    async with bot_session(settings.bot_token) as bot:
        log.info("Notification worker started")
        await notification_delivery_loop(bot)


def main() -> None:
    from bot.observability import configure_logging

    configure_logging()
    asyncio.run(run())


if __name__ == "__main__":
    main()
