#!/usr/bin/env python3
"""CRM API runs as its own process; the Telegram process can fail or stop without affecting it.

Needs CRM_DATABASE_URL pointing at an initialized CRM PostgreSQL database.
The Telegram process runs the real startup path of bot.app.main() with a placeholder
token and a simulated Telegram update. It forwards through the real signed HTTP client
with forbidden database imports. CRM persists the event before polling acknowledges it.
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

TELEGRAM_PROCESS = """
import asyncio
import importlib.abc
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

class NoCRM(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, *args):
        if fullname.startswith(("sqlalchemy", "psycopg", "bot.storage", "bot.handlers", "bot.webapp")) or (fullname.startswith("bot.crm_") and fullname != "bot.crm_client"):
            raise AssertionError("Forbidden Telegram dependency: " + fullname)
sys.meta_path.insert(0, NoCRM())
from aiogram.types import Update
import bot.app as application
import bot.bot_client as clients
application.__file__ = str(Path(os.environ["TEST_BOT_DIR"]) / "bot" / "app.py")
application._apply_ngrok_public_url = lambda: None

calls = 0
async def updates(**kwargs):
    global calls
    calls += 1
    if calls == 1:
        return [Update.model_validate({"update_id": 991, "message": {"message_id": 1, "date": 1, "chat": {"id": 7, "type": "private"}, "from": {"id": 7, "is_bot": False, "first_name": "Test"}, "text": "/start"}})]
    assert kwargs["offset"] == 992
    Path(os.environ["TEST_BOT_DIR"], "accepted").write_text("durable")
    await asyncio.Event().wait()
bot = SimpleNamespace(id=123456, get_updates=updates, get_me=AsyncMock(return_value=SimpleNamespace(username="test_bot")), session=SimpleNamespace(close=AsyncMock()))
clients.make_bot = lambda token: bot
asyncio.run(application.main())
"""


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def process_env(port: int, *, listen: bool) -> dict:
    env = dict(os.environ)
    env.update({
        "BOT_TOKEN": "123456:placeholder-token",
        "WEBAPP_HOST": "127.0.0.1",
        "WEBAPP_PORT": str(port),
        "WEBAPP_LISTEN": "1" if listen else "0",
        "WEBAPP_DEV_BYPASS": "1",
        "WEBAPP_NGROK_AUTO": "0",
        "MANAGER_TELEGRAM_IDS": "2",
        "CRM_API_BASE_URL": "",
        "CRM_SERVICE_KEYS_JSON": json.dumps([{"kid": "ingress", "service": "telegram-service",
            "secret": "test-ingress-secret-32-characters", "scopes": ["telegram.update.ingest"]}]),
    })
    return env


def get_json(url: str) -> tuple[int, dict]:
    request = urllib.request.Request(url, headers={"X-Dev-Customer-Id": "1"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return response.status, json.loads(response.read() or b"{}")


def wait_for(url: str, timeout: float = 90) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            urllib.request.urlopen(url, timeout=2).close()
            return
        except Exception:
            time.sleep(0.5)
    raise AssertionError(f"CRM API did not start: {url}")


def main() -> None:
    if not os.environ.get("CRM_DATABASE_URL") or os.environ.get("CRM_TEST_DATABASE") != "1":
        raise SystemExit("Disposable CRM_DATABASE_URL and CRM_TEST_DATABASE=1 are required")
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    api_log = tempfile.NamedTemporaryFile("w+", suffix="-api.log", delete=False)
    bot_log = tempfile.NamedTemporaryFile("w+", suffix="-bot.log", delete=False)
    api = subprocess.Popen(
        [sys.executable, "-m", "bot.crm_api_main"],
        cwd=ROOT, env=process_env(port, listen=True), stdout=api_log, stderr=subprocess.STDOUT,
    )
    bot = None
    bot_directory = tempfile.TemporaryDirectory()
    try:
        wait_for(base + "/api/v1/openapi.json")
        status, body = get_json(base + "/api/v1/applications")
        assert status == 200 and body.get("success") is True, body

        transport_env = process_env(free_port(), listen=False)
        transport_env.update({"CRM_DATABASE_URL": "", "CRM_API_BASE_URL": base,
                              "TEST_BOT_DIR": bot_directory.name, "REDIS_URL": ""})
        bot = subprocess.Popen(
            [sys.executable, "-c", TELEGRAM_PROCESS],
            cwd=ROOT, env=transport_env,
            stdout=bot_log, stderr=subprocess.STDOUT,
        )
        deadline = time.monotonic() + 30
        accepted = Path(bot_directory.name) / "accepted"
        while not accepted.exists() and bot.poll() is None and time.monotonic() < deadline:
            time.sleep(0.1)
        assert accepted.exists(), "Telegram did not receive durable acceptance from CRM"
        sys.path.insert(0, str(ROOT))
        from bot import crm_db
        from bot.telegram_inbox_models import TelegramInbox
        crm_db.init_crm_db()
        with crm_db.independent_session() as db:
            assert db.get(TelegramInbox, (123456, 991)) is not None
        assert bot.poll() is None, "Telegram process exited during startup; see its log"
        assert api.poll() is None, "CRM API exited while the Telegram process was running"
        status, _ = get_json(base + "/api/v1/applications")
        assert status == 200

        bot.kill()
        bot.wait(timeout=30)
        assert api.poll() is None, "CRM API stopped when the Telegram process was killed"
        status, body = get_json(base + "/api/v1/applications")
        assert status == 200 and body.get("success") is True
        print("OK: CRM API keeps serving after the Telegram process is killed")
    finally:
        for proc in (bot, api):
            if proc is not None and proc.poll() is None:
                proc.kill()
                proc.wait(timeout=30)
        bot_directory.cleanup()
        api_log.close()
        bot_log.close()


if __name__ == "__main__":
    main()
