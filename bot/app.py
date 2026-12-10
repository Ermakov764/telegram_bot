import asyncio
import fcntl
import logging
from pathlib import Path

from aiogram import Dispatcher

from bot.bot_client import make_bot
from aiogram.fsm.storage.memory import MemoryStorage

from bot.config import settings
from bot.ngrok_url import fetch_ngrok_https_url
from bot.forum_topics import verify_forum_chat
from bot.handlers import routers

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("bot")
_LOCK_FILE = None


def _acquire_single_instance_lock() -> None:
    global _LOCK_FILE
    lock_path = Path(__file__).resolve().parent.parent / "data" / ".bot.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    _LOCK_FILE = open(lock_path, "w", encoding="utf-8")
    try:
        fcntl.flock(_LOCK_FILE.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit(
            "Уже работает другой экземпляр бота. "
            "Остановите его: pkill -f 'python -m bot'"
        )
    _LOCK_FILE.write(str(__import__("os").getpid()))
    _LOCK_FILE.flush()


def _apply_ngrok_public_url() -> None:
    auto = settings.webapp_ngrok_auto
    live = fetch_ngrok_https_url()
    if live and (auto or not (settings.webapp_public_url or "").strip()):
        settings.webapp_public_url = live
        if auto:
            log.info("WEBAPP_PUBLIC_URL из ngrok: %s", live)


async def main() -> None:
    _acquire_single_instance_lock()
    _apply_ngrok_public_url()
    try:
        from bot.crm_db import init_crm_db
        from bot.crm_outbox import hydrate_outbox_from_pg
        from bot.storage import store as memory_store

        init_crm_db()
        hydrate_outbox_from_pg(memory_store)
    except Exception:
        log.exception("CRM PostgreSQL init skipped")
    if not settings.bot_token.strip():
        raise SystemExit(
            "Задайте BOT_TOKEN в .env (скопируйте из .env.example). Токен: @BotFather"
        )
    bot = make_bot(settings.bot_token)
    try:
        settings.bot_username = (await bot.get_me()).username or ""
    except Exception:
        log.warning("Не удалось определить имя бота для ссылок приглашения")
    dp = Dispatcher(storage=MemoryStorage())
    for r in routers:
        dp.include_router(r)

    api_task = None
    server = None
    from bot.order_reminders import reminder_loop
    reminder_task = asyncio.create_task(reminder_loop(bot))
    from bot.executor_notify import notification_retry_loop
    notification_task = asyncio.create_task(notification_retry_loop(bot))
    from bot.manager_shifts import shift_timer_loop
    shift_task = asyncio.create_task(shift_timer_loop())
    if settings.webapp_listen:
        import uvicorn

        from bot.webapp_api import app as webapp_app

        config = uvicorn.Config(
            webapp_app,
            host=settings.webapp_host,
            port=settings.webapp_port,
            log_level="warning",
            loop="asyncio",
        )
        server = uvicorn.Server(config)
        api_task = asyncio.create_task(server.serve())
        pub = (settings.webapp_public_url or "").strip()
        if pub:
            log.info("Mini App: %s (локально http://%s:%s)", pub, settings.webapp_host, settings.webapp_port)
        else:
            log.info(
                "Mini App API: http://%s:%s (задайте WEBAPP_PUBLIC_URL + HTTPS для кнопки в Telegram)",
                settings.webapp_host,
                settings.webapp_port,
            )

    if settings.forum_chat_id():
        log.info("Forum Topics: chat_id=%s", settings.forum_chat_id())
    elif not (settings.webapp_public_url or "").strip():
        log.info(
            "Панель менеджера: Forum не задан — используйте Mini App (WEBAPP_PUBLIC_URL) или MANAGER_FORUM_CHAT_ID"
        )

    try:
        await dp.start_polling(bot)
    finally:
        reminder_task.cancel()
        notification_task.cancel()
        shift_task.cancel()
        await asyncio.gather(reminder_task, notification_task, shift_task, return_exceptions=True)
        if server and api_task:
            server.should_exit = True
            await api_task


if __name__ == "__main__":
    asyncio.run(main())
