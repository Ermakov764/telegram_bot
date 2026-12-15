#!/usr/bin/env python3
"""Notification worker is a separate process: it holds no CRM lock while Telegram hangs,
and a job claimed by a crashed worker is delivered by the next one.

Needs CRM_DATABASE_URL pointing at an initialized CRM PostgreSQL database.
The Telegram client is replaced by a recording fake; the worker code path is the real one.
"""
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import text

from bot import crm_db
from bot.crm_core_models import NotificationJob
from bot.crm_unit_of_work import transaction
from bot.notification_queue import enqueue

WORKER_STUB = """
import asyncio, json, os, sys
from contextlib import asynccontextmanager
from types import SimpleNamespace
sys.path.insert(0, os.environ["REPO_ROOT"])
import bot.notification_worker as worker

LOG = os.environ["NOTIFY_LOG"]
HANG = os.environ.get("NOTIFY_HANG") == "1"


def record(event):
    with open(LOG, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, ensure_ascii=False) + "\\n")


class FakeTelegram:
    async def send_message(self, chat_id, text, **kwargs):
        record({"event": "start", "chat_id": chat_id, "text": text})
        if HANG:
            await asyncio.sleep(600)
        record({"event": "sent", "chat_id": chat_id, "text": text})
        return SimpleNamespace(message_id=777)


@asynccontextmanager
async def fake_session(token):
    yield FakeTelegram()


worker.bot_session = fake_session
worker.main()
"""


def start_worker(log: Path, hang: bool) -> subprocess.Popen:
    env = dict(os.environ)
    env.update({"REPO_ROOT": str(ROOT), "NOTIFY_LOG": str(log), "NOTIFY_HANG": "1" if hang else "0"})
    return subprocess.Popen([sys.executable, "-c", WORKER_STUB], cwd=ROOT, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def events(log: Path) -> list[dict]:
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line]


def wait_for_event(log: Path, name: str, timeout: float = 60) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if any(item["event"] == name for item in events(log)):
            return
        time.sleep(0.2)
    raise AssertionError(f"worker did not reach event {name!r}")


def job_row(identifier: str) -> NotificationJob | None:
    with crm_db.session() as db:
        return db.get(NotificationJob, identifier)


def wait_for_status(identifier: str, status: str, timeout: float = 60) -> NotificationJob:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        row = job_row(identifier)
        if row is not None and row.status == status:
            return row
        time.sleep(0.5)
    row = job_row(identifier)
    raise AssertionError(f"{identifier} status={row.status if row else None}, expected {status}")


async def lock_wait_seconds() -> float:
    started = time.monotonic()
    async with transaction():
        pass
    return time.monotonic() - started


def main() -> None:
    if not os.environ.get("CRM_DATABASE_URL"):
        raise SystemExit("CRM_DATABASE_URL is required")
    if os.environ.get("CRM_TEST_DATABASE") != "1":
        raise SystemExit("Set CRM_TEST_DATABASE=1: the test cancels all active notification jobs")
    crm_db.init_crm_db()
    with crm_db.session() as db, db.begin():
        db.execute(text(
            "UPDATE crm_notification_jobs SET status = 'cancelled', lease_token = NULL, "
            "error_code = 'test_reset' WHERE status IN ('pending', 'sending')"
        ))
    chat = 770_000_000 + os.getpid() % 1_000_000
    first, second = f"notify-{uuid.uuid4().hex}", f"notify-{uuid.uuid4().hex}"
    with crm_db.session() as db, db.begin():
        enqueue(db, first, chat_id=chat, text="первое")
        enqueue(db, second, chat_id=chat, text="второе")

    time.sleep(2)
    assert job_row(first).status == "pending", "job must wait while no worker runs"
    print("OK: notifications wait durably while the Notification Service is down")

    log = Path(tempfile.mkstemp(suffix="-notify.jsonl")[1])
    hanging = start_worker(log, hang=True)
    try:
        wait_for_event(log, "start")
        waited = asyncio.run(lock_wait_seconds())
        assert waited < 3, f"CRM transaction waited {waited:.1f}s while Telegram was hanging"
        print(f"OK: CRM transaction acquired in {waited:.2f}s while Telegram send hangs")
    finally:
        hanging.kill()
        hanging.wait(timeout=30)

    with crm_db.session() as db:
        rows = {identifier: db.get(NotificationJob, identifier) for identifier in (first, second)}
    claimed = [identifier for identifier, row in rows.items() if row.status == "sending"]
    assert len(claimed) == 1, {key: (row.status, row.attempts) for key, row in rows.items()}
    claimed_id = claimed[0]
    other_id = second if claimed_id == first else first
    assert rows[claimed_id].attempts == 1 and rows[other_id].status == "pending"
    with crm_db.session() as db, db.begin():
        db.execute(text("UPDATE crm_notification_jobs SET available_at = :past WHERE id = :id"),
                   {"past": datetime.now(timezone.utc) - timedelta(seconds=5), "id": claimed_id})

    recovery = start_worker(log, hang=False)
    try:
        done_claimed = wait_for_status(claimed_id, "delivered")
        done_other = wait_for_status(other_id, "delivered")
    finally:
        recovery.kill()
        recovery.wait(timeout=30)
    assert done_claimed.attempts == 2, done_claimed.attempts
    assert done_other.attempts == 1, done_other.attempts
    sent = sorted(item["text"] for item in events(log) if item["event"] == "sent")
    assert sent == sorted(["первое", "второе"]), sent
    print("OK: job claimed by a crashed worker is re-delivered by the next worker")


if __name__ == "__main__":
    main()
