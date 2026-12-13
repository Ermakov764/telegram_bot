"""Lifecycle of the embedded Mini App HTTP server."""
import asyncio
import logging
from contextlib import asynccontextmanager

from bot.config import settings

log = logging.getLogger(__name__)


@asynccontextmanager
async def mini_app_server():
    if not settings.webapp_listen:
        yield
        return

    import uvicorn
    from bot.webapp_api import app

    config = uvicorn.Config(
        app,
        host=settings.webapp_host,
        port=settings.webapp_port,
        log_level="warning",
        loop="asyncio",
    )
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve(), name="mini-app-server")
    try:
        public_url = (settings.webapp_public_url or "").strip()
        if public_url:
            log.info("Mini App: %s (локально http://%s:%s)", public_url, settings.webapp_host, settings.webapp_port)
        else:
            log.info(
                "Mini App API: http://%s:%s (задайте WEBAPP_PUBLIC_URL + HTTPS для кнопки в Telegram)",
                settings.webapp_host,
                settings.webapp_port,
            )
        yield
    finally:
        server.should_exit = True
        await task
