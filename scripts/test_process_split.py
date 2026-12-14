#!/usr/bin/env python3
"""CRM API runs as its own process; the Telegram process can fail or stop without affecting it.

Needs CRM_DATABASE_URL pointing at an initialized CRM PostgreSQL database.
The Telegram process runs the real startup path of bot.app.main() with a placeholder
token, but its polling loop is replaced by an idle loop. This checks process
independence (start, run, kill), not Telegram delivery.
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
import bot.app as application

async def idle(*args, **kwargs):
    while True:
        await asyncio.sleep(1)

application.run_polling = idle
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
    if not os.environ.get("CRM_DATABASE_URL"):
        raise SystemExit("CRM_DATABASE_URL is required")
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    api_log = tempfile.NamedTemporaryFile("w+", suffix="-api.log", delete=False)
    bot_log = tempfile.NamedTemporaryFile("w+", suffix="-bot.log", delete=False)
    api = subprocess.Popen(
        [sys.executable, "-m", "bot.crm_api_main"],
        cwd=ROOT, env=process_env(port, listen=True), stdout=api_log, stderr=subprocess.STDOUT,
    )
    bot = None
    try:
        wait_for(base + "/api/v1/openapi.json")
        status, body = get_json(base + "/api/v1/applications")
        assert status == 200 and body.get("success") is True, body

        bot = subprocess.Popen(
            [sys.executable, "-c", TELEGRAM_PROCESS],
            cwd=ROOT, env=process_env(free_port(), listen=False),
            stdout=bot_log, stderr=subprocess.STDOUT,
        )
        time.sleep(15)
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
        api_log.close()
        bot_log.close()


if __name__ == "__main__":
    main()
