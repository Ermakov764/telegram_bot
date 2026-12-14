"""Delivery leases are independent of CRM state and external network latency."""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from bot import crm_db
from bot.crm_core_models import NotificationJob
from bot.crm_transactions import bind_session, current_session
from bot.notification_queue import claim_one, deliver_notifications, enqueue, finish


@pytest.fixture
def queue(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'queue.db'}")
    crm_db.Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(crm_db, "_Session", factory)
    monkeypatch.setattr(crm_db, "init_crm_db", lambda: None)
    with factory.begin() as db:
        enqueue(db, "notice", chat_id=7, text="Ready")
    yield factory
    engine.dispose()


def test_enqueue_rollback_and_idempotency(queue):
    with queue.begin() as db:
        enqueue(db, "notice", chat_id=7, text="Repeated")
        assert db.get(NotificationJob, "notice").payload["text"] == "Ready"
    with pytest.raises(ValueError):
        with queue.begin() as db:
            enqueue(db, "rolled-back", chat_id=7, text="Discard")
            raise ValueError()
    with queue() as db:
        assert db.get(NotificationJob, "rolled-back") is None


def test_expired_lease_is_reclaimed_and_old_worker_cannot_ack(queue):
    first = claim_one()
    assert claim_one() is None
    with queue.begin() as db:
        db.get(NotificationJob, "notice").available_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    second = claim_one()
    assert second[1] != first[1]
    assert not finish(first[0], first[1], message_id=1)
    assert finish(second[0], second[1], message_id=2)
    assert claim_one() is None


def test_network_runs_outside_transaction_and_failure_is_retried(queue):
    class Bot:
        async def send_message(self, **payload):
            assert current_session() is None
            with queue.begin() as db:
                enqueue(db, "concurrent-write", chat_id=8, text="Other operation")
            raise OSError("Telegram unavailable")

    assert asyncio.run(deliver_notifications(Bot(), limit=1)) == 0
    with queue() as db:
        job = db.get(NotificationJob, "notice")
        assert job.status == "pending"
        assert job.attempts == 1
        assert job.last_error == "Telegram unavailable"
        assert db.get(NotificationJob, "concurrent-write") is not None


def test_success_and_delivery_inside_crm_transaction_rejected(queue):
    class Bot:
        async def send_message(self, **payload):
            return SimpleNamespace(message_id=42)

    with queue() as db, bind_session(db):
        with pytest.raises(RuntimeError, match="independent"):
            claim_one()
    assert asyncio.run(deliver_notifications(Bot())) == 1
    with queue() as db:
        assert db.get(NotificationJob, "notice").message_id == 42
        assert db.get(NotificationJob, "notice").status == "delivered"


@pytest.mark.parametrize("kind", ["photo", "document"])
def test_attachment_delivery_uses_correct_telegram_method(queue, kind):
    calls = []

    class Bot:
        async def send_message(self, **payload):
            return SimpleNamespace(message_id=1)

        async def send_photo(self, **payload):
            calls.append(("photo", payload))
            return SimpleNamespace(message_id=2)

        async def send_document(self, **payload):
            calls.append(("document", payload))
            return SimpleNamespace(message_id=3)

    with queue.begin() as db:
        enqueue(db, "attachment", chat_id=7, text="Receipt", file_id="telegram-file", content_kind=kind)
    assert asyncio.run(deliver_notifications(Bot())) == 2
    assert calls == [(kind, {"chat_id": 7, kind: "telegram-file", "caption": "Receipt"})]
