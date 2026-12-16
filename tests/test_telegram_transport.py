"""The polling process must not import or connect to CRM persistence."""
import asyncio
import os
import json
import shutil
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

from aiogram.types import Update

from services.telegram_service.client import CRMError
from services.telegram_service.polling import run_polling


def test_polling_acknowledges_only_after_durable_acceptance(monkeypatch):
    event = Update.model_validate({"update_id": 9, "message": {
        "message_id": 1, "date": 1, "chat": {"id": 7, "type": "private"},
        "from": {"id": 7, "is_bot": False, "first_name": "Test"}, "text": "/start",
    }})
    client = SimpleNamespace(ingest_update=AsyncMock(side_effect=[
        CRMError(503, "crm_unavailable", "offline", None), {"accepted": True},
    ]))
    calls = []

    async def get_updates(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return [event]
        assert client.ingest_update.await_count == 2
        assert kwargs["offset"] == 10
        raise asyncio.CancelledError

    monkeypatch.setattr("services.telegram_service.polling.asyncio.sleep", AsyncMock())
    async def scenario():
        try:
            await run_polling(SimpleNamespace(id=123, get_updates=get_updates), client)
        except asyncio.CancelledError:
            pass
    asyncio.run(scenario())
    assert calls[0]["offset"] is None
    assert client.ingest_update.call_args.args[0:2] == (7, 123)


def test_actual_startup_without_database_modules_or_credentials(tmp_path):
    code = r'''
import asyncio
import importlib.abc
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

class NoCRM(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, *args):
        if fullname == "bot" or fullname.startswith(("bot.", "sqlalchemy", "psycopg")):
            raise AssertionError("Forbidden import in Telegram process: " + fullname)
sys.meta_path.insert(0, NoCRM())
from aiogram.types import Update
import services.telegram_service.app as application
application.settings.telegram_health_port = 0
application.settings.telegram_service_lock_path = Path(sys.argv[1]) / "polling.lock"
client = SimpleNamespace(ingest_update=AsyncMock(return_value={"accepted": True}))
class Client:
    def __init__(self, *args, **kwargs): pass
    ingest_update = client.ingest_update
    async def __aenter__(self): return self
    async def __aexit__(self, *args): pass
application.IngressClient = Client
requests = []
async def updates(**kwargs):
    requests.append(kwargs)
    if len(requests) == 1:
        return [Update.model_validate({"update_id": 1, "message": {"message_id": 1, "date": 1, "chat": {"id": 7, "type": "private"}, "from": {"id": 7, "first_name": "Test", "is_bot": False}, "text": "/start"}})]
    assert kwargs["offset"] == 2
    raise asyncio.CancelledError
bot = SimpleNamespace(id=123, get_updates=updates, get_me=AsyncMock(return_value=SimpleNamespace(username="test_bot")), session=SimpleNamespace(close=AsyncMock()))
application.Bot = lambda token: bot
async def run():
    try: await application.main()
    except asyncio.CancelledError: pass
    assert client.ingest_update.await_count == 1
    bot.session.close.assert_awaited_once()
asyncio.run(run())
print("PASS isolated Telegram startup and polling")
'''
    standalone = tmp_path / "services" / "telegram_service"
    shutil.copytree(Path("services/telegram_service"), standalone, ignore=shutil.ignore_patterns("__pycache__"))
    env = {**os.environ, "CRM_DATABASE_URL": "", "BOT_TOKEN": "123:test",
           "CRM_API_BASE_URL": "http://crm.invalid", "REDIS_URL": "",
           "CRM_SERVICE_KEYS_JSON": json.dumps([{"kid": "test", "service": "telegram-service",
             "secret": "s" * 32, "scopes": ["telegram.update.ingest"]}])}
    result = subprocess.run([os.environ.get("TELEGRAM_TEST_PYTHON", sys.executable), "-c", code, str(tmp_path)], env=env,
                            cwd=tmp_path, capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr


def test_health_distinguishes_running_and_ready():
    import socket
    from time import monotonic
    import aiohttp
    from services.telegram_service.health import Health, health_server

    async def scenario():
        health = Health()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        async with health_server(health, "127.0.0.1", port), aiohttp.ClientSession() as client:
            base = f"http://127.0.0.1:{port}"
            async with client.get(base + "/health") as response:
                assert response.status == 200
            async with client.get(base + "/ready") as response:
                assert response.status == 503
            health.last_poll = monotonic()
            async with client.get(base + "/ready") as response:
                assert response.status == 200
            health.crm_available = False
            async with client.get(base + "/ready") as response:
                assert response.status == 503
            health.crm_available = True
            health.last_poll -= 100
            async with client.get(base + "/ready") as response:
                assert response.status == 503
    asyncio.run(scenario())


def test_sigterm_closes_standalone_sessions(tmp_path):
    import signal
    import socket
    import time
    import urllib.error
    import urllib.request

    standalone = tmp_path / "services" / "telegram_service"
    shutil.copytree(Path("services/telegram_service"), standalone, ignore=shutil.ignore_patterns("__pycache__"))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    code = r'''
import asyncio
from pathlib import Path
from types import SimpleNamespace
import services.telegram_service.app as app
from services.telegram_service.__main__ import run

async def updates(**kwargs):
    await asyncio.Event().wait()
async def close():
    Path("telegram-closed").touch()
app.Bot = lambda token: SimpleNamespace(id=123, get_updates=updates, session=SimpleNamespace(close=close))
original_close = app.IngressClient.close
async def close_crm(self):
    await original_close(self)
    Path("crm-closed").touch()
app.IngressClient.close = close_crm
asyncio.run(run())
'''
    env = {**os.environ, "BOT_TOKEN": "123:test", "CRM_API_BASE_URL": "http://crm.invalid",
           "TELEGRAM_HEALTH_PORT": str(port), "TELEGRAM_HEALTH_HOST": "127.0.0.1",
           "CRM_SERVICE_KEYS_JSON": json.dumps([{"kid": "test", "service": "telegram-service",
                 "secret": "s" * 32, "scopes": ["telegram.update.ingest"]}])}
    process = subprocess.Popen([os.environ.get("TELEGRAM_TEST_PYTHON", sys.executable), "-c", code],
                               cwd=tmp_path, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and process.poll() is None:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as response:
                    assert response.status == 200
                break
            except (OSError, urllib.error.URLError):
                time.sleep(0.1)
        else:
            raise AssertionError("Health server did not start")
        process.send_signal(signal.SIGTERM)
        stdout, stderr = process.communicate(timeout=10)
        assert process.returncode == 0, stdout + stderr
        assert (tmp_path / "telegram-closed").exists()
        assert (tmp_path / "crm-closed").exists()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
