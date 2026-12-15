"""CRM API and Mini App server as a process that does not run Telegram polling.

State lives in PostgreSQL: every CRM transaction loads its working set under the shared
CRM advisory lock, so this process and the Telegram process see the same data.
"""
import asyncio
import logging

import uvicorn

from bot.app import _apply_ngrok_public_url
from bot.config import settings

log = logging.getLogger("crm_api")


async def _prepare_state() -> None:
    from bot.crm_db import init_crm_db
    from bot.crm_outbox import hydrate_outbox_from_pg
    from bot.crm_unit_of_work import transaction
    from bot.storage import store

    init_crm_db()
    async with transaction():
        hydrate_outbox_from_pg(store)


def main() -> None:
    from bot.observability import configure_logging

    configure_logging()
    _apply_ngrok_public_url()
    asyncio.run(_prepare_state())
    log.info("CRM API: http://%s:%s", settings.webapp_host, settings.webapp_port)
    uvicorn.run(
        "bot.webapp_api:app",
        host=settings.webapp_host,
        port=settings.webapp_port,
        log_config=None,
        log_level="info",
    )


if __name__ == "__main__":
    main()
