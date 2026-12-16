"""The polling process must not import or connect to CRM persistence."""
import asyncio
import os
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

from aiogram.types import Update

from bot.crm_client import CRMError
from bot.telegram_runtime import run_polling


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

    monkeypatch.setattr("bot.telegram_runtime.asyncio.sleep", AsyncMock())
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
        if fullname.startswith(("sqlalchemy", "psycopg", "bot.storage", "bot.handlers", "bot.webapp")) or (fullname.startswith("bot.crm_") and fullname != "bot.crm_client"):
            raise AssertionError("Forbidden import in Telegram process: " + fullname)
sys.meta_path.insert(0, NoCRM())
from aiogram.types import Update
import bot.app as application
import bot.bot_client as clients
import bot.crm_client as crm

application.__file__ = str(Path(sys.argv[1]) / "bot" / "app.py")
application._apply_ngrok_public_url = lambda: None
client = SimpleNamespace(ingest_update=AsyncMock(return_value={"accepted": True}))
class Client:
    def __init__(self, **kwargs): pass
    ingest_update = client.ingest_update
    async def __aenter__(self): return self
    async def __aexit__(self, *args): pass
crm.build_crm_client = Client
requests = []
async def updates(**kwargs):
    requests.append(kwargs)
    if len(requests) == 1:
        return [Update.model_validate({"update_id": 1, "message": {"message_id": 1, "date": 1, "chat": {"id": 7, "type": "private"}, "from": {"id": 7, "first_name": "Test", "is_bot": False}, "text": "/start"}})]
    assert kwargs["offset"] == 2
    raise asyncio.CancelledError
bot = SimpleNamespace(id=123, get_updates=updates, get_me=AsyncMock(return_value=SimpleNamespace(username="test_bot")), session=SimpleNamespace(close=AsyncMock()))
clients.make_bot = lambda token: bot
async def run():
    try: await application.main()
    except asyncio.CancelledError: pass
    assert client.ingest_update.await_count == 1
    bot.session.close.assert_awaited_once()
asyncio.run(run())
print("PASS isolated Telegram startup and polling")
'''
    env = {**os.environ, "CRM_DATABASE_URL": "", "BOT_TOKEN": "123:test",
           "CRM_API_BASE_URL": "http://crm.invalid", "REDIS_URL": ""}
    result = subprocess.run([sys.executable, "-c", code, str(tmp_path)], env=env,
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
