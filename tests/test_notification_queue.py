"""Delivery leases are independent of CRM state and external network latency."""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from bot import crm_db
from services.crm.infrastructure.database import engine as crm_engine
from bot.crm_core_models import NotificationJob
from bot.crm_transactions import bind_session, current_session
from bot.notification_queue import claim_one, deliver_notifications, enqueue, finish


@pytest.fixture
def queue(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'queue.db'}")
    crm_db.Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(crm_engine, "_Session", factory)
    monkeypatch.setattr(crm_engine, "init_crm_db", lambda: None)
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


def test_card_updates_wait_for_predecessor_and_reuse_message(queue):
    from bot.notification_cards import enqueue_card

    metadata = {}
    with queue.begin() as db:
        first = enqueue_card(db, metadata, key="payment", chat_id=7, text="First")
        assert enqueue_card(db, metadata, key="payment", chat_id=7, text="First") == first
        second = enqueue_card(db, metadata, key="payment", chat_id=7, text="Second")
    # Consume the unrelated fixture notification.
    claim = claim_one()
    assert claim[0] == "notice"
    finish(claim[0], claim[1], message_id=1)
    claim = claim_one()
    assert claim[0] == first
    assert claim_one() is None
    finish(claim[0], claim[1], message_id=42)
    claim = claim_one()
    assert claim[0] == second
    assert claim[2]["message_id"] == 42


def test_card_sender_edits_and_recreates_only_missing_message():
    from aiogram.exceptions import TelegramBadRequest
    from aiogram.methods import EditMessageText
    from bot.notification_cards import deliver_card

    class Bot:
        failure = None
        sent = 0

        async def edit_message_text(self, **payload):
            if self.failure:
                raise TelegramBadRequest(method=EditMessageText(text="x", chat_id=7, message_id=42), message=self.failure)
            return True

        async def send_message(self, **payload):
            self.sent += 1
            return SimpleNamespace(message_id=99)

    bot = Bot()
    payload = {"chat_id": 7, "text": "Updated", "message_id": 42}
    assert asyncio.run(deliver_card(bot, dict(payload))).message_id == 42
    bot.failure = "message is not modified"
    assert asyncio.run(deliver_card(bot, dict(payload))).message_id == 42
    bot.failure = "message to edit not found"
    assert asyncio.run(deliver_card(bot, dict(payload))).message_id == 99
    bot.failure = "can't parse entities"
    with pytest.raises(TelegramBadRequest):
        asyncio.run(deliver_card(bot, dict(payload)))
    assert bot.sent == 1


def _consume_notice_fixture():
    claim = claim_one()
    assert claim is not None and claim[0] == "notice"
    finish(claim[0], claim[1], message_id=0)


def test_revoked_recipient_cancelled_before_send(queue, monkeypatch):
    from bot.config import settings

    _consume_notice_fixture()
    monkeypatch.setattr(settings, "manager_telegram_ids", "7")
    with queue.begin() as db:
        enqueue(db, "a-revoked", chat_id=7, text="Ready", required_role="manager")
    monkeypatch.setattr(settings, "manager_telegram_ids", "")
    assert claim_one() is None
    with queue() as db:
        job = db.get(NotificationJob, "a-revoked")
        assert job.status == "cancelled"
        assert job.error_code == "access_revoked"


def test_revoked_staff_grant_blocks_sensitive_delivery(queue, monkeypatch):
    from datetime import datetime, timezone

    from bot import crm_db
    from bot.config import settings

    _consume_notice_fixture()
    monkeypatch.setattr(settings, "crm_staff_from_db", True)
    with queue.begin() as db:
        db.add(crm_db.StaffGrantRow(
            telegram_id=7, role="manager", state="revoked", version=1,
            issued_by=0, updated_at=datetime.now(timezone.utc),
        ))
        enqueue(db, "a-grant", chat_id=7, text="Receipt", required_role="manager",
                sensitive=True)
    assert claim_one() is None
    with queue() as db:
        job = db.get(NotificationJob, "a-grant")
        assert job.status == "cancelled"
        assert job.error_code == "access_revoked"


def test_reassigned_manager_job_cancelled_before_send(queue, monkeypatch):
    from datetime import datetime, timezone

    from bot import crm_db
    from bot.config import settings

    _consume_notice_fixture()
    monkeypatch.setattr(settings, "manager_telegram_ids", "7,8")
    now = datetime.now(timezone.utc)
    with queue.begin() as db:
        db.add(crm_db.ApplicationEntity(
            id="app", customer_telegram_id=1, status="active",
            body={"manager_panel": {"owner_id": 7}}, updated_at=now,
        ))
        enqueue(db, "a-reassign", chat_id=7, text="Ready", required_role="manager",
                application_id="app")
    with queue.begin() as db:
        db.get(crm_db.ApplicationEntity, "app").body = {"manager_panel": {"owner_id": 8}}
    assert claim_one() is None
    with queue() as db:
        job = db.get(NotificationJob, "a-reassign")
        assert job.status == "cancelled"
        assert job.error_code == "assignment_changed"


def test_cancelled_predecessor_releases_dependent_job(queue):
    from bot.crm_core_models import NotificationDependency

    _consume_notice_fixture()
    with queue.begin() as db:
        enqueue(db, "a-parent", chat_id=7, text="Parent")
        enqueue(db, "a-child", chat_id=7, text="Child")
        db.add(NotificationDependency(job_id="a-child", previous_job_id="a-parent"))
        db.get(NotificationJob, "a-parent").status = "cancelled"
    claim = claim_one()
    assert claim[0] == "a-child"
    assert finish(claim[0], claim[1], message_id=5)


def test_pending_predecessor_keeps_dependent_job_blocked(queue):
    from bot.crm_core_models import NotificationDependency

    _consume_notice_fixture()
    with queue.begin() as db:
        enqueue(db, "b-parent", chat_id=7, text="Parent")
        enqueue(db, "b-child", chat_id=7, text="Child")
        db.add(NotificationDependency(job_id="b-child", previous_job_id="b-parent"))
    claim = claim_one()
    assert claim[0] == "b-parent"


def test_max_attempts_moves_to_dead_letter(queue, monkeypatch):
    from bot.config import settings

    _consume_notice_fixture()
    monkeypatch.setattr(settings, "notification_max_attempts", 1)
    with queue.begin() as db:
        enqueue(db, "a-exhausted", chat_id=7, text="Ready")

    class Bot:
        async def send_message(self, **payload):
            raise OSError("Telegram down")

    assert asyncio.run(deliver_notifications(Bot(), limit=1)) == 0
    with queue() as db:
        job = db.get(NotificationJob, "a-exhausted")
        assert job.status == "dead_letter"
        assert job.error_code == "telegram_unavailable"


def test_retry_after_delay_is_honored(queue):
    from datetime import datetime, timezone

    _consume_notice_fixture()
    with queue.begin() as db:
        enqueue(db, "a-retry", chat_id=7, text="Ready")
    claim = claim_one()
    assert claim[0] == "a-retry"
    before = datetime.now(timezone.utc)
    assert finish(claim[0], claim[1], error="rate", attempts=1,
                  error_code="rate_limited", disposition="rate_limit", retry_after=30)
    with queue() as db:
        job = db.get(NotificationJob, "a-retry")
        assert job.status == "pending"
        delta = (job.available_at.replace(tzinfo=timezone.utc) - before).total_seconds()
        assert 25 <= delta <= 35


def test_dead_letter_requeue_guard(queue):
    from bot.notification_queue import requeue_dead_letter

    with queue.begin() as db:
        enqueue(db, "a-bad", chat_id=7, text="Ready")
        job = db.get(NotificationJob, "a-bad")
        job.status = "dead_letter"
        job.error_code = "invalid_markup"
    assert not requeue_dead_letter("a-bad")
    with queue() as db:
        assert db.get(NotificationJob, "a-bad").status == "dead_letter"
    assert requeue_dead_letter("a-bad", force=True)
    with queue() as db:
        assert db.get(NotificationJob, "a-bad").status == "pending"


def test_ufs_attachment_delivered_as_signed_link(queue, monkeypatch):
    from datetime import datetime, timezone

    from bot import crm_db
    from bot.config import settings

    monkeypatch.setattr(settings, "webapp_public_url", "https://crm.example")
    monkeypatch.setattr(settings, "bot_token", "secret")
    calls = []
    _consume_notice_fixture()

    class Bot:
        async def send_message(self, **payload):
            calls.append(("message", payload))
            return SimpleNamespace(message_id=9)

        async def send_document(self, **payload):
            calls.append(("document", payload))
            return SimpleNamespace(message_id=10)

    with queue.begin() as db:
        db.add(crm_db.ApplicationEntity(
            id="app", customer_telegram_id=1, status="active", body={},
            updated_at=datetime.now(timezone.utc),
        ))
        enqueue(db, "a-ufs", chat_id=7, text="Receipt", file_id="ufs:v1",
                sensitive=True, application_id="app", file_name="receipt.pdf")
    assert asyncio.run(deliver_notifications(Bot(), limit=1)) == 1
    assert len(calls) == 1
    method, payload = calls[0]
    assert method == "message"
    assert "document" not in payload and "photo" not in payload
    assert "signed_file_id" not in payload
    assert "/content" in payload["text"]
    assert "download=1" in payload["text"]
    assert "dl=" in payload["text"]


def test_authority_revoked_after_claim_blocks_telegram_call(queue, monkeypatch):
    import bot.notification_queue as nq
    from bot.config import settings

    _consume_notice_fixture()
    monkeypatch.setattr(settings, "manager_telegram_ids", "7")
    with queue.begin() as db:
        enqueue(db, "a-race", chat_id=7, text="Ready", required_role="manager")
    original_claim = nq.claim_one

    def claim_then_revoke(**kwargs):
        claim = original_claim(**kwargs)
        monkeypatch.setattr(settings, "manager_telegram_ids", "")
        return claim

    monkeypatch.setattr(nq, "claim_one", claim_then_revoke)
    calls = []

    class Bot:
        async def send_message(self, **payload):
            calls.append(payload)
            return SimpleNamespace(message_id=1)

    assert asyncio.run(deliver_notifications(Bot(), limit=1)) == 0
    assert calls == []
    with queue() as db:
        job = db.get(NotificationJob, "a-race")
        assert job.status == "cancelled"
        assert job.error_code == "access_revoked"


def test_expired_leases_stop_at_attempt_limit(queue, monkeypatch):
    from bot.config import settings

    _consume_notice_fixture()
    monkeypatch.setattr(settings, "notification_max_attempts", 2)
    with queue.begin() as db:
        enqueue(db, "a-lease", chat_id=7, text="Ready")

    for _ in range(2):
        assert claim_one() is not None
        with queue.begin() as db:
            db.get(NotificationJob, "a-lease").available_at = datetime.now(timezone.utc) - timedelta(seconds=1)

    assert claim_one() is None
    with queue() as db:
        job = db.get(NotificationJob, "a-lease")
        assert job.status == "dead_letter"
        assert job.error_code == "lease_expired"
        assert job.attempts == 2
        assert job.outcome_unknown is True


def test_unknown_outcome_is_kept_until_delivery_is_confirmed(queue):
    _consume_notice_fixture()
    with queue.begin() as db:
        enqueue(db, "a-timeout", chat_id=7, text="Ready")
    claim = claim_one()
    assert finish(claim[0], claim[1], error="timeout", attempts=claim[3],
                  error_code="delivery_unknown", disposition="unknown")
    with queue.begin() as db:
        job = db.get(NotificationJob, "a-timeout")
        assert job.status == "pending"
        assert job.outcome_unknown is True
        job.available_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    claim = claim_one()
    assert finish(claim[0], claim[1], message_id=3)
    with queue() as db:
        job = db.get(NotificationJob, "a-timeout")
        assert job.status == "delivered"
        assert job.outcome_unknown is False


def test_customer_signed_link_is_limited_to_its_own_application(monkeypatch):
    from starlette.requests import Request

    from bot.config import settings
    from bot.file_download_token import make_file_download_token
    import bot.webapp_api as webapp_api

    monkeypatch.setattr(settings, "bot_token", "secret")
    monkeypatch.setattr(webapp_api, "is_manager", lambda uid: False)
    roles = {1: "customer", 2: "customer"}
    monkeypatch.setattr(webapp_api, "store", SimpleNamespace(get_role=roles.get))
    _user_for_file_download = webapp_api._user_for_file_download
    app = SimpleNamespace(id="app", customer_telegram_id=1)

    def request_with(token):
        return Request({"type": "http", "method": "GET", "path": "/", "headers": [],
                        "query_string": f"dl={token}".encode()})

    user = _user_for_file_download(request_with(make_file_download_token(1, "app", "file-1")),
                                   "app", "file-1", app=app)
    assert user.telegram_id == 1
    stranger = make_file_download_token(2, "app", "file-1")
    with pytest.raises(HTTPException) as error:
        _user_for_file_download(request_with(stranger), "app", "file-1", app=app)
    assert error.value.status_code == 401

    roles[1] = "executor"
    with pytest.raises(HTTPException) as error:
        _user_for_file_download(request_with(make_file_download_token(1, "app", "file-1")),
                                "app", "file-1", app=app)
    assert error.value.status_code == 401
    with pytest.raises(HTTPException) as error:
        _user_for_file_download(request_with(make_file_download_token(1, "app", "file-1")),
                                "app", "file-1")
    assert error.value.status_code == 401

