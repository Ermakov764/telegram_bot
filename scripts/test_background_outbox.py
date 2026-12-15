#!/usr/bin/env python3
"""Background producers write durable jobs in the same CRM transaction as the business change.

Needs CRM_DATABASE_URL pointing at an initialized CRM PostgreSQL database.
The Telegram client must not be called while a CRM transaction is open.
"""
import asyncio
import os
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select

from bot import crm_db
from bot.crm_core_models import NotificationJob
from bot.crm_unit_of_work import transaction
from bot.queued_bot import QueuedBot
from bot.storage import store


class ForbiddenBot:
    def __getattr__(self, name):
        raise AssertionError(f"Telegram method {name} was called directly")


def jobs_for(chat_id: int) -> list[NotificationJob]:
    with crm_db.session() as db:
        rows = db.scalars(select(NotificationJob)).all()
        return [row for row in rows if (row.payload or {}).get("chat_id") == chat_id]


async def commit_scenario(customer: int, chat: int) -> None:
    async with transaction():
        store.create_application(customer)
        queued = QueuedBot(ForbiddenBot())
        await queued.send_message(chat, "Заявка создана")
        await queued.send_document(chat, "file-1", caption="Чек")
        await queued.edit_message_text("Обновлено", chat_id=chat, message_id=42)


async def rollback_scenario(customer: int, chat: int) -> None:
    try:
        async with transaction():
            store.create_application(customer)
            await QueuedBot(ForbiddenBot()).send_message(chat, "Не должно появиться")
            raise ValueError("business rule failed")
    except ValueError:
        pass


async def outside_transaction_delegates() -> None:
    calls = []

    class Recorder:
        async def send_message(self, chat_id, text, **kwargs):
            calls.append((chat_id, text))
            return SimpleNamespace(message_id=1)

    await QueuedBot(Recorder()).send_message(9001, "прямой вызов")
    assert calls == [(9001, "прямой вызов")], calls


async def main() -> None:
    if not os.environ.get("CRM_DATABASE_URL"):
        raise SystemExit("CRM_DATABASE_URL is required")
    crm_db.init_crm_db()
    base = 880_000_000 + os.getpid() % 1_000_000
    commit_chat, rollback_chat = base, base + 1
    commit_customer, rollback_customer = base + 2, base + 3

    await commit_scenario(commit_customer, commit_chat)
    jobs = jobs_for(commit_chat)
    assert len(jobs) == 3, [job.payload for job in jobs]
    methods = sorted(job.payload.get("method", "send_message") for job in jobs)
    assert "upsert_card" in methods, methods
    assert any(job.payload.get("document") == "file-1" for job in jobs), [job.payload for job in jobs]
    assert all(job.status == "pending" for job in jobs)
    async with transaction():
        assert any(app.customer_telegram_id == commit_customer for app in store.applications.values())
    print("OK: business change and its notifications committed together")

    await rollback_scenario(rollback_customer, rollback_chat)
    assert jobs_for(rollback_chat) == []
    async with transaction():
        assert not any(app.customer_telegram_id == rollback_customer for app in store.applications.values())
    print("OK: rolled-back business change leaves no notification behind")

    await outside_transaction_delegates()
    print("OK: outside a CRM transaction the facade delegates to the Telegram client")


if __name__ == "__main__":
    asyncio.run(main())
