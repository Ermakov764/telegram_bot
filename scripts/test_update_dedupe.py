#!/usr/bin/env python3
"""A redelivered Telegram update creates no duplicate business operation.

Needs CRM_DATABASE_URL (initialized) and CRM_TEST_DATABASE=1.
The production ingress and dialog worker deduplicate and execute a draft-creation handler.
"""
import asyncio
import os
import random
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot import crm_db
from bot.telegram_inbox_models import TelegramInbox
from bot.telegram_ingress_api import persist_update
from bot.crm_dialog_worker import process_next
from datetime import datetime, timezone
from bot.crm_unit_of_work import transaction
from bot.storage import store


def applications_for(customer: int) -> int:
    async def count():
        async with transaction():
            return sum(1 for app in store.applications.values() if app.customer_telegram_id == customer)

    return asyncio.run(count())


async def deliver(update_id: int, customer: int, *, fail: bool, calls: list) -> None:
    async def handler(bot, event):
        calls.append(event.update_id)
        store.create_application(customer)
        if fail:
            raise RuntimeError("handler failed after creating a draft")

    payload = {"update_id": update_id, "message": {
        "message_id": update_id, "date": 1,
        "chat": {"id": customer, "type": "private"},
        "from": {"id": customer, "is_bot": False, "first_name": "Test"}, "text": "/start",
    }}
    persist_update(customer, payload, customer)
    with crm_db.independent_session() as db, db.begin():
        row = db.get(TelegramInbox, (customer, update_id))
        row.available_at = datetime.now(timezone.utc)
    await process_next(SimpleNamespace(feed_update=handler), SimpleNamespace(id=customer))


def main() -> None:
    if not os.environ.get("CRM_DATABASE_URL"):
        raise SystemExit("CRM_DATABASE_URL is required")
    if os.environ.get("CRM_TEST_DATABASE") != "1":
        raise SystemExit("Set CRM_TEST_DATABASE=1: the test writes drafts and processed update ids")
    crm_db.init_crm_db()
    base = random.randint(1_000_000_000, 2_000_000_000)
    customer, failing_customer = base, base + 1
    update_id, failing_update_id = base * 10, base * 10 + 1

    calls: list[int] = []
    asyncio.run(deliver(update_id, customer, fail=False, calls=calls))
    asyncio.run(deliver(update_id, customer, fail=False, calls=calls))
    assert calls == [update_id], calls
    assert applications_for(customer) == 1, applications_for(customer)
    with crm_db.session() as db:
        assert db.get(TelegramInbox, (customer, update_id)).status == "done"
    print("OK: a redelivered update is skipped; the business operation happens once")

    asyncio.run(deliver(failing_update_id, failing_customer, fail=True, calls=calls))
    assert applications_for(failing_customer) == 0, "failed handler must roll back its draft"
    with crm_db.session() as db:
        assert db.get(TelegramInbox, (failing_customer, failing_update_id)).status == "pending", "failed update must stay retryable"
    asyncio.run(deliver(failing_update_id, failing_customer, fail=False, calls=calls))
    assert applications_for(failing_customer) == 1
    print("OK: a failed update rolls back together with its marker and is processed on redelivery")


if __name__ == "__main__":
    main()
