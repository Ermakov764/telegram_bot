"""Local process health, independent from the CRM database."""
from contextlib import asynccontextmanager
from dataclasses import dataclass
from time import monotonic

from aiohttp import web


@dataclass
class Health:
    last_poll: float = 0
    crm_available: bool = True

    @property
    def ready(self):
        return self.last_poll > 0 and monotonic() - self.last_poll < 90 and self.crm_available


@asynccontextmanager
async def health_server(health: Health, host: str, port: int):
    async def live(request):
        return web.json_response({"status": "alive"})

    async def ready(request):
        return web.json_response({"status": "ready" if health.ready else "waiting"},
                                 status=200 if health.ready else 503)

    app = web.Application()
    app.router.add_get("/health", live)
    app.router.add_get("/ready", ready)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner, host, port).start()
        yield
    finally:
        await runner.cleanup()
