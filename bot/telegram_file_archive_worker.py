"""Copy committed Telegram attachments to S3 outside CRM transactions."""
import asyncio
import logging
import time

from bot import crm_db
from bot.bot_client import bot_session
from bot.config import settings
from bot.file_service_client import fetch_original, upload_bytes, ufs_enabled
from bot.telegram_file_archive import backfill, claim, finish

log = logging.getLogger(__name__)


async def archive_one(bot, job):
    from bot.webapp_files import download_telegram_file

    raw, mime, downloaded_name = await download_telegram_file(bot, job["file_id"], use_archive=False)
    name = job["name"] or downloaded_name
    version = await asyncio.to_thread(
        upload_bytes, scope_id=job["id"], actor_id="telegram-archive", name=name,
        raw=raw, idempotency_key=job["id"], source="telegram-archive",
    )
    saved, _ = await asyncio.to_thread(fetch_original, version, job["id"])
    if saved != raw:
        raise ValueError("ArchiveReadbackMismatch")
    await asyncio.to_thread(finish, job, version_id=version)


async def run():
    crm_db.init_crm_db()
    if not ufs_enabled():
        raise RuntimeError("File archiving requires configured UFS")
    next_scan = 0
    async with bot_session(settings.bot_token) as bot:
        while True:
            try:
                if time.monotonic() >= next_scan:
                    await asyncio.to_thread(backfill)
                    next_scan = time.monotonic() + 3600
                job = await asyncio.to_thread(claim)
                if job is None:
                    await asyncio.sleep(5)
                    continue
                try:
                    await archive_one(bot, job)
                    log.info("Telegram attachment archived", extra={"archive_id": job["id"]})
                except Exception as exc:
                    await asyncio.to_thread(finish, job, error=type(exc).__name__)
                    log.warning("Telegram archive retry scheduled", extra={"archive_id": job["id"], "error_type": type(exc).__name__})
            except Exception as exc:
                log.error("Telegram archive worker retry", extra={"error_type": type(exc).__name__})
                await asyncio.sleep(10)


if __name__ == "__main__":
    from bot.observability import configure_logging

    configure_logging()
    asyncio.run(run())
