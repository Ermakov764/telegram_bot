"""Process bootstrap for storage, Telegram polling and the Mini App server."""
import asyncio
import fcntl
import logging
import os
from contextlib import contextmanager
from pathlib import Path

from bot.bot_client import bot_session
from bot.telegram_runtime import run_polling
from bot.webapp_server import mini_app_server

from bot.config import settings
from bot.ngrok_url import fetch_ngrok_https_url
from bot.handlers import routers

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("bot")


@contextmanager
def _single_instance_lock():
    lock_path = Path(__file__).resolve().parent.parent / "data" / ".bot.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+", encoding="utf-8") as lock_file:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Уже работает другой экземпляр бота.")
        lock_file.seek(0)
        lock_file.truncate()
        lock_file.write(str(os.getpid()))
        lock_file.flush()
        yield


def _apply_ngrok_public_url() -> None:
    auto = settings.webapp_ngrok_auto
    live = fetch_ngrok_https_url()
    if live and (auto or not (settings.webapp_public_url or "").strip()):
        settings.webapp_public_url = live
        if auto:
            log.info("WEBAPP_PUBLIC_URL из ngrok: %s", live)


async def main() -> None:
    with _single_instance_lock():
        _apply_ngrok_public_url()
        from bot.crm_db import init_crm_db
        from bot.crm_outbox import hydrate_outbox_from_pg
        from bot.crm_unit_of_work import transaction
        from bot.storage import store

        init_crm_db()
        async with transaction():
            hydrate_outbox_from_pg(store)
        from bot.crm_client import build_crm_client, set_client

        crm_client = None
        if (settings.crm_api_base_url or "").strip():
            crm_client = build_crm_client()
            set_client(crm_client)
            log.info("CRM API client: %s", settings.crm_api_base_url)
        if not settings.bot_token.strip():
            raise SystemExit(
                "Задайте BOT_TOKEN в .env (скопируйте из .env.example). Токен: @BotFather"
            )
        async with bot_session(settings.bot_token) as bot:
            try:
                settings.bot_username = (await bot.get_me()).username or ""
            except Exception:
                log.warning("Не удалось определить имя бота для ссылок приглашения")
            if not (settings.webapp_public_url or "").strip():
                log.info(
                    "Панель менеджера: задайте WEBAPP_PUBLIC_URL — Mini App будет доступен из Telegram"
                )
            async with mini_app_server():
                if crm_client is not None:
                    async with crm_client:
                        await run_polling(bot, routers, manager_shifts_enabled=settings.manager_shifts_enabled)
                else:
                    await run_polling(bot, routers, manager_shifts_enabled=settings.manager_shifts_enabled)


if __name__ == "__main__":
    asyncio.run(main())
