"""Owns Telegram and HTTP sessions for the standalone transport."""
import fcntl
import logging
import os
from contextlib import contextmanager
from aiogram import Bot

from .client import IngressClient
from .health import Health, health_server
from .polling import run_polling
from .settings import settings


@contextmanager
def _single_instance_lock():
    path = settings.telegram_service_lock_path
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Telegram polling is already running")
        lock.seek(0)
        lock.truncate()
        lock.write(str(os.getpid()))
        lock.flush()
        yield


async def main():
    key = settings.ingress_key()
    with _single_instance_lock():
        bot = Bot(settings.bot_token)
        try:
            async with IngressClient(settings.crm_api_base_url, kid=key["kid"], secret=key["secret"]) as client:
                health = Health()
                async with health_server(health, settings.telegram_health_host, settings.telegram_health_port):
                    await run_polling(bot, client, health)
        finally:
            await bot.session.close()


def configure_logging():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
