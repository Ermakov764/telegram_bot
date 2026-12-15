#!/usr/bin/env python3
"""Dialog state lives in Redis and survives a Telegram Service restart; losing Redis
resets only the dialog step, while the customer's draft in PostgreSQL remains.

Needs CRM_DATABASE_URL (initialized) and REDIS_URL on a disposable Redis database.
"""
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from redis import Redis

from bot import crm_db
from bot.crm_unit_of_work import transaction
from bot.storage import store

PROCESS = """
import asyncio, json, os, sys
sys.path.insert(0, os.environ["REPO_ROOT"])
from aiogram.fsm.storage.base import StorageKey
from bot.fsm_storage import build_fsm_storage

MODE, CHAT = os.environ["MODE"], int(os.environ["CHAT"])
KEY = StorageKey(bot_id=1, chat_id=CHAT, user_id=CHAT)


async def main():
    storage = build_fsm_storage()
    print("storage=" + type(storage).__name__, flush=True)
    if MODE == "write":
        await storage.set_state(KEY, "NewApplication:topic")
        await storage.set_data(KEY, {"app_id": "app-draft", "draft_date": "2026-12-31"})
    else:
        state = await storage.get_state(KEY)
        data = await storage.get_data(KEY)
        print("state=" + json.dumps({"state": state, "data": data}, ensure_ascii=False), flush=True)
    await storage.close()


asyncio.run(main())
"""


def run_process(mode: str, chat: int) -> dict:
    env = dict(os.environ)
    env.update({"REPO_ROOT": str(ROOT), "MODE": mode, "CHAT": str(chat)})
    result = subprocess.run([sys.executable, "-c", PROCESS], cwd=ROOT, env=env,
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr[-2000:]
    lines = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    return lines


async def create_draft(customer: int) -> str:
    async with transaction():
        return store.create_application(customer).id


async def draft_exists(customer: int, app_id: str) -> bool:
    async with transaction():
        app = store.applications.get(app_id)
        return app is not None and app.customer_telegram_id == customer


def main() -> None:
    url = os.environ.get("REDIS_URL", "")
    if not url or not os.environ.get("CRM_DATABASE_URL"):
        raise SystemExit("REDIS_URL and CRM_DATABASE_URL are required")
    if os.environ.get("CRM_TEST_DATABASE") != "1":
        raise SystemExit("Set CRM_TEST_DATABASE=1: the test flushes the Redis database")
    crm_db.init_crm_db()
    redis = Redis.from_url(url)
    redis.flushdb()

    chat = 660_000_000 + os.getpid() % 1_000_000
    draft_id = asyncio.run(create_draft(chat))

    written = run_process("write", chat)
    assert written["storage"] == "RedisStorage", written
    restored = json.loads(run_process("read", chat)["state"])
    assert restored == {"state": "NewApplication:topic",
                        "data": {"app_id": "app-draft", "draft_date": "2026-12-31"}}, restored
    print("OK: dialog state survives a Telegram Service restart (Redis-backed)")

    redis.flushdb()
    after_flush = json.loads(run_process("read", chat)["state"])
    assert after_flush == {"state": None, "data": {}}, after_flush
    assert asyncio.run(draft_exists(chat, draft_id)), "draft was lost together with Redis"
    print("OK: Redis flush resets the dialog step but keeps the draft in PostgreSQL")
    redis.flushdb()


if __name__ == "__main__":
    main()
