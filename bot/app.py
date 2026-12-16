"""Standalone Telegram transport bootstrap. Business state belongs to CRM."""
import asyncio
import fcntl
import logging
import os
from contextlib import contextmanager
from pathlib import Path

from bot.bot_client import bot_session
from bot.telegram_runtime import run_polling
from bot.telegram_protocol import INGRESS_SCOPE

from bot.config import settings
from bot.ngrok_url import fetch_ngrok_https_url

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
        from bot.crm_client import build_crm_client

        crm_client = build_crm_client(required_scope=INGRESS_SCOPE)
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
            async with crm_client:
                await run_polling(bot, crm_client)


if __name__ == "__main__":
    asyncio.run(main())
