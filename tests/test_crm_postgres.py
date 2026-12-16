"""PostgreSQL process isolation. Uses a newly created disposable database only."""
import os
import subprocess
import sys
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from bot import crm_db
from services.crm.infrastructure.database import engine as crm_engine
from bot.crm_repositories import CRMRepository
from bot.storage import CRMState


@pytest.fixture
def postgres_database():
    url = os.environ.get("CRM_TEST_ADMIN_URL")
    if not url:
        pytest.skip("CRM_TEST_ADMIN_URL is required for PostgreSQL integration tests")
    name = "crm_test_" + uuid4().hex
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    isolated_url = make_url(url).set(database=name).render_as_string(hide_password=False)
    engine = create_engine(isolated_url)
    crm_db.Base.metadata.create_all(engine)
    try:
        yield isolated_url, sessionmaker(engine, expire_on_commit=False)
    finally:
        engine.dispose()
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()


def test_independent_backends_cannot_overwrite_committed_state(postgres_database):
    url, factory = postgres_database
    with factory.begin() as db:
        CRMRepository(db).import_payload(CRMState().payload())
    code = '''
import asyncio
from bot.storage import store
async def run():
    async with store.transaction():
        value = store.sequences.get("concurrent", 0)
        await asyncio.sleep(0.3)
        store.sequences["concurrent"] = value + 1
        store.save()
asyncio.run(run())
'''
    env = {**os.environ, "CRM_DATABASE_URL": url, "WEBAPP_PRODUCTION": "false"}
    processes = [subprocess.Popen([sys.executable, "-c", code], env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for _ in range(3)]
    for process in processes:
        stdout, stderr = process.communicate(timeout=45)
        assert process.returncode == 0, stdout + stderr
    with factory() as db:
        assert CRMRepository(db).load()["sequences"]["concurrent"] == 3


def test_postgres_import_readback_and_failure_rollback(postgres_database, monkeypatch):
    from bot.crm_migration import import_and_verify

    _, factory = postgres_database
    monkeypatch.setattr(crm_engine, "init_crm_db", lambda: None)
    monkeypatch.setattr(crm_engine, "crm_pg_enabled", lambda: True)
    payload = CRMState().payload()
    payload["owner_events"] = [{"event_id": "legacy", "event_name": "application_submitted",
                                "origin": "domain", "occurred_at": "2026-01-01T00:00:00+00:00"}]
    with pytest.raises(RuntimeError, match="injected"):
        with factory.begin() as db:
            assert import_and_verify(db, payload)["verified"]
            raise RuntimeError("injected")
    with factory() as db:
        assert CRMRepository(db).revision() is None
        assert db.get(crm_db.OwnerAnalyticsEventRow, "legacy") is None
    with factory.begin() as db:
        assert import_and_verify(db, payload)["imported"]
        assert not import_and_verify(db, payload)["imported"]
    with factory() as db:
        assert db.get(crm_db.OwnerAnalyticsEventRow, "legacy") is not None


def test_database_rejects_unbalanced_and_mutated_financial_journal(postgres_database):
    from datetime import datetime, timezone
    from sqlalchemy.exc import DBAPIError
    from bot.crm_ledger_schema import install_ledger_guards
    from bot.crm_repositories import FinancialLedger

    _, factory = postgres_database
    with factory() as db:
        install_ledger_guards(db.bind)
    with factory.begin() as db:
        identifier = FinancialLedger(db).post(source_key="receipt:1", operation_type="customer_receipt",
                                              debit="cash", credit="customer_funds", amount_kopecks=100,
                                              occurred_at=datetime.now(timezone.utc).isoformat())
    with pytest.raises(DBAPIError, match="immutable"):
        with factory.begin() as db:
            db.execute(text("DELETE FROM crm_financial_postings WHERE operation_id = :id"), {"id": identifier})
    with pytest.raises(DBAPIError, match="balanced"):
        with factory.begin() as db:
            db.execute(text("INSERT INTO crm_financial_operations "
                            "(id, source_key, operation_type, occurred_at, body) "
                            "VALUES ('unbalanced', 'bad', 'receipt', 'unknown', '{}')"))


def test_read_only_transactions_preserve_postgres_rows(postgres_database, monkeypatch):
    import asyncio
    from dataclasses import asdict
    from bot.crm_unit_of_work import PostgresStore
    from bot.domain_models import ApplicationDraft

    _, factory = postgres_database
    with factory() as db:
        crm_db.Base.metadata.create_all(db.bind)
    monkeypatch.setattr(crm_engine, "_Session", factory)
    monkeypatch.setattr(crm_engine, "init_crm_db", lambda: None)
    monkeypatch.setattr(crm_engine, "crm_pg_enabled", lambda: True)
    payload = CRMState().payload()
    payload["applications"] = [asdict(ApplicationDraft(id="app", customer_telegram_id=7))]
    payload["roles"] = {"7": "customer"}
    with factory.begin() as db:
        CRMRepository(db).import_payload(payload)

    def versions():
        with factory() as db:
            return {
                table: db.execute(text(f"SELECT xmin::text FROM {table} ORDER BY xmin::text")).scalars().all()
                for table in ("crm_applications", "crm_store_aux", "crm_core_revision")
            }

    before = versions()
    store = PostgresStore()

    async def scenario():
        for _ in range(3):
            async with store.transaction():
                assert store.applications["app"].customer_telegram_id == 7
                assert store.get_role(7) == "customer"
    asyncio.run(scenario())
    assert versions() == before


def test_notification_claim_skips_locked_job(postgres_database, monkeypatch):
    from sqlalchemy import select
    from bot.notification_queue import NotificationJob, claim_one, enqueue, finish

    _, factory = postgres_database
    with factory() as db:
        crm_db.Base.metadata.create_all(db.bind)
    monkeypatch.setattr(crm_engine, "_Session", factory)
    monkeypatch.setattr(crm_engine, "init_crm_db", lambda: None)
    with factory.begin() as db:
        enqueue(db, "first", chat_id=1, text="First")
        enqueue(db, "second", chat_id=2, text="Second")
    with factory.begin() as locked:
        locked.scalar(select(NotificationJob).where(NotificationJob.id == "first").with_for_update())
        claim = claim_one()
        assert claim[0] == "second"
        assert finish(claim[0], claim[1], message_id=8)
    assert claim_one()[0] == "first"


def test_slow_telegram_does_not_block_crm_write(postgres_database, monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from bot.notification_queue import deliver_notifications, enqueue
    from bot.crm_unit_of_work import PostgresStore

    _, factory = postgres_database
    with factory() as db:
        crm_db.Base.metadata.create_all(db.bind)
    monkeypatch.setattr(crm_engine, "_Session", factory)
    monkeypatch.setattr(crm_engine, "init_crm_db", lambda: None)
    monkeypatch.setattr(crm_engine, "crm_pg_enabled", lambda: True)
    with factory.begin() as db:
        CRMRepository(db).import_payload(CRMState().payload())
        enqueue(db, "slow", chat_id=1, text="Ready")

    async def scenario():
        sending = asyncio.Event()
        release = asyncio.Event()

        class Bot:
            async def send_message(self, **payload):
                sending.set()
                await release.wait()
                return SimpleNamespace(message_id=7)

        async def change_crm():
            store = PostgresStore()
            async with store.transaction():
                store.set_role(7, "manager")

        delivery = asyncio.create_task(deliver_notifications(Bot()))
        try:
            await asyncio.wait_for(sending.wait(), timeout=2)
            await asyncio.wait_for(change_crm(), timeout=2)
            with factory() as db:
                assert CRMRepository(db).load()["roles"]["7"] == "manager"
        finally:
            release.set()
            await delivery
    asyncio.run(scenario())


def test_card_dependency_serializes_updates_on_postgres(postgres_database, monkeypatch):
    from bot.notification_cards import enqueue_card
    from bot.notification_queue import claim_one, finish

    _, factory = postgres_database
    with factory() as db:
        crm_db.Base.metadata.create_all(db.bind)
    monkeypatch.setattr(crm_engine, "_Session", factory)
    monkeypatch.setattr(crm_engine, "init_crm_db", lambda: None)
    metadata = {}
    with factory.begin() as db:
        first = enqueue_card(db, metadata, key="payment", chat_id=7, text="First")
        second = enqueue_card(db, metadata, key="payment", chat_id=7, text="Second")
    claim = claim_one()
    assert claim[0] == first
    assert claim_one() is None
    assert finish(claim[0], claim[1], message_id=42)
    claim = claim_one()
    assert claim[0] == second
    assert claim[2]["message_id"] == 42


def test_telegram_ingress_and_transactional_dialog(postgres_database, monkeypatch):
    """Signed HTTP acceptance, replays, rollback, FSM persistence and live aiogram routes."""
    import asyncio
    import json
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime, timedelta, timezone
    from types import SimpleNamespace
    from aiogram import Bot, Dispatcher
    from aiogram.client.session.base import BaseSession
    from aiogram.types import Message, User
    from aiogram.fsm.storage.base import StorageKey
    from fastapi.testclient import TestClient
    from bot import storage
    from bot.config import settings
    from bot.crm_dialog_worker import process_next
    from bot.crm_unit_of_work import PostgresStore
    from bot.dialog_storage import DialogStorage
    from services.telegram_service.signing import signed_headers
    from bot.telegram_ingress_api import persist_update
    from bot.telegram_inbox_models import TelegramInbox, TelegramDialog
    from services.telegram_service.protocol import INGRESS_PATH
    from bot.webapp_api import app

    _, factory = postgres_database
    with factory() as db:
        crm_db.Base.metadata.create_all(db.bind)
    monkeypatch.setattr(crm_engine, "_Session", factory)
    monkeypatch.setattr(crm_engine, "init_crm_db", lambda: None)
    monkeypatch.setattr(crm_engine, "crm_pg_enabled", lambda: True)
    monkeypatch.setattr(settings, "bot_token", "123:test")
    monkeypatch.setattr(settings, "crm_api_base_url", "")
    monkeypatch.setattr(settings, "crm_staff_from_db", False)
    monkeypatch.setattr(settings, "crm_service_keys_json", json.dumps([
        {"kid": "ingress", "service": "telegram-service", "secret": "s" * 32,
         "scopes": ["telegram.update.ingest"]},
    ]))
    st = PostgresStore()
    monkeypatch.setattr(storage, "store", st)
    with factory.begin() as db:
        CRMRepository(db).import_payload(CRMState().payload())

    def payload(identifier, text="/start", actor=7):
        return {"update_id": identifier, "message": {
            "message_id": identifier, "date": 1, "chat": {"id": actor, "type": "private"},
            "from": {"id": actor, "is_bot": False, "first_name": "Test"}, "text": text,
        }}

    def submit(event, *, bot_id=123, actor=7):
        raw = json.dumps({"bot_id": bot_id, "update": event}, separators=(",", ":")).encode()
        headers = signed_headers(method="POST", path=INGRESS_PATH, body=raw, acting_user_id=actor,
                                 kid="ingress", secret=b"s" * 32, request_id="ingress-test")
        headers["Content-Type"] = "application/json"
        with TestClient(app) as client:
            return client.post(INGRESS_PATH, content=raw, headers=headers)

    async def forbidden_lock(*args, **kwargs):
        raise AssertionError("Ingress must not acquire the global CRM lock")
    with monkeypatch.context() as patch:
        patch.setattr("services.crm.infrastructure.database.unit_of_work.acquire_database_lock", forbidden_lock)
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: submit(payload(1)), range(2)))
        assert [response.status_code for response in responses] == [202, 202]
        assert sorted(response.json()["data"]["duplicate"] for response in responses) == [False, True]
        assert submit(payload(1, "different")).status_code == 409
        assert submit(payload(2), bot_id=999).status_code == 403
        assert submit(payload(2), actor=8).status_code == 403
    with factory() as db:
        assert db.query(TelegramInbox).count() == 1

    dialog = DialogStorage()
    key = StorageKey(bot_id=123, chat_id=7, user_id=7)
    async def fail(bot, update):
        storage.store.create_application(7)
        await dialog.set_state(key, "discard")
        await dialog.set_data(key, {"discard": True})
        raise RuntimeError("injected")
    asyncio.run(process_next(SimpleNamespace(feed_update=fail), SimpleNamespace(id=123)))
    with factory.begin() as db:
        row = db.get(TelegramInbox, (123, 1))
        assert row.status == "pending" and row.attempts == 1
        row.available_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        assert db.query(TelegramDialog).count() == 0
        assert CRMRepository(db).load()["applications"] == []

    async def succeed(bot, update):
        storage.store.create_application(7)
        await dialog.set_state(key, "saved")
        await dialog.set_data(key, {"saved": True})
    asyncio.run(process_next(SimpleNamespace(feed_update=succeed), SimpleNamespace(id=123)))
    assert not asyncio.run(process_next(SimpleNamespace(feed_update=fail), SimpleNamespace(id=123)))
    with factory() as db:
        assert db.get(TelegramInbox, (123, 1)).status == "done"
        assert db.query(TelegramDialog).one().state == "saved"
        assert len(CRMRepository(db).load()["applications"]) == 1

    # Existing dedupe markers survive the deployment cutover.
    from bot.crm_service_models import ProcessedUpdate
    persist_update(123, payload(20), 7)
    with factory.begin() as db:
        db.add(ProcessedUpdate(update_id=20))
    asyncio.run(process_next(SimpleNamespace(feed_update=fail), SimpleNamespace(id=123)))
    with factory() as db:
        assert db.get(TelegramInbox, (123, 20)).status == "done"
        assert len(CRMRepository(db).load()["applications"]) == 1

    # A deferred event blocks only later events from its own actor.
    from bot.crm_dialog_worker import record_failure, next_update, worker_lock
    for identifier, actor in [(100, 70), (101, 70), (102, 80)]:
        persist_update(456, payload(identifier, actor=actor), actor)
    record_failure(456, 100, RuntimeError("retry"))
    with factory() as db:
        assert next_update(db, 456).update_id == 102
    for _ in range(7):
        record_failure(456, 100, RuntimeError("retry"))
    with factory() as db:
        assert db.get(TelegramInbox, (456, 100)).status == "dead"
        assert next_update(db, 456).update_id == 101
    with worker_lock():
        with pytest.raises(RuntimeError, match="already running"):
            with worker_lock():
                pass
    with worker_lock():
        pass

    # The complete router set executes on the CRM side through the same inbox.
    class TelegramSession(BaseSession):
        def __init__(self):
            super().__init__()
            self.sent = []
        async def close(self): pass
        async def stream_content(self, *args, **kwargs):
            yield b""
        async def make_request(self, bot, method, timeout=None):
            self.sent.append(method)
            if method.__api_method__ == "getMe":
                return User(id=123, is_bot=True, first_name="Bot", username="test_bot")
            if method.__api_method__ in {"sendMessage", "editMessageText"}:
                return Message(message_id=1000 + len(self.sent), date=datetime.now(timezone.utc),
                               chat={"id": method.chat_id, "type": "private"}, text=method.text)
            return True

    async def real_dialog():
        from bot.handlers import routers
        dispatcher = Dispatcher(storage=DialogStorage())
        for router in routers:
            dispatcher.include_router(router)
        session = TelegramSession()
        bot = Bot("123:test", session=session)
        for identifier, content in [(2, "/start"), (3, "Новая заявка")]:
            persist_update(123, payload(identifier, content, actor=42), 42)
        async with st.transaction():
            st.set_role(42, "customer")
        assert await process_next(dispatcher, bot)
        assert await process_next(dispatcher, bot)
        async with st.transaction():
            drafts = st.customer_applications(42)
            assert len(drafts) == 1 and drafts[0].status == "draft"
        from services.telegram_service.protocol import ALLOWED_UPDATES
        assert set(dispatcher.resolve_used_update_types()) <= set(ALLOWED_UPDATES)
        assert any("Нов" in (getattr(method, "text", "") or "") for method in session.sent)
        for router in list(dispatcher.sub_routers):
            router._parent_router = None
        dispatcher.sub_routers.clear()
        await dispatcher.storage.close()
        await bot.session.close()
    asyncio.run(real_dialog())


def test_process_next_groups_media_album(postgres_database, monkeypatch):
    """Album messages sharing one media_group_id are fed and acknowledged together."""
    import asyncio
    from types import SimpleNamespace
    from bot import storage
    from bot.config import settings
    from bot.crm_dialog_worker import process_next
    from bot.crm_unit_of_work import PostgresStore
    from bot.telegram_ingress_api import persist_update
    from bot.telegram_inbox_models import TelegramInbox

    _, factory = postgres_database
    with factory() as db:
        crm_db.Base.metadata.create_all(db.bind)
    monkeypatch.setattr(crm_engine, "_Session", factory)
    monkeypatch.setattr(crm_engine, "init_crm_db", lambda: None)
    monkeypatch.setattr(crm_engine, "crm_pg_enabled", lambda: True)
    monkeypatch.setattr(settings, "bot_token", "123:test")
    monkeypatch.setattr(settings, "crm_api_base_url", "")
    monkeypatch.setattr(settings, "crm_staff_from_db", False)
    st = PostgresStore()
    monkeypatch.setattr(storage, "store", st)
    with factory.begin() as db:
        CRMRepository(db).import_payload(CRMState().payload())

    def payload(identifier, media_group_id=None, actor=7):
        message = {
            "message_id": identifier, "date": 1,
            "chat": {"id": actor, "type": "private"},
            "from": {"id": actor, "is_bot": False, "first_name": "Test"},
            "text": f"photo {identifier}",
        }
        if media_group_id:
            message["media_group_id"] = media_group_id
        return {"update_id": identifier, "message": message}

    # Two photos of one album followed by an unrelated text update from the same actor.
    for identifier, group_id in [(10, "album-A"), (11, "album-A"), (12, None)]:
        persist_update(123, payload(identifier, group_id), 7)

    fed = []

    async def record(bot, update):
        fed.append(update.message.media_group_id)

    assert asyncio.run(process_next(SimpleNamespace(feed_update=record), SimpleNamespace(id=123)))
    assert fed == ["album-A", "album-A"]
    with factory() as db:
        assert db.get(TelegramInbox, (123, 10)).status == "done"
        assert db.get(TelegramInbox, (123, 11)).status == "done"
        assert db.get(TelegramInbox, (123, 12)).status == "pending"

    # The unrelated update is processed on its own next call.
    fed.clear()
    assert asyncio.run(process_next(SimpleNamespace(feed_update=record), SimpleNamespace(id=123)))
    assert fed == [None]
    with factory() as db:
        assert db.get(TelegramInbox, (123, 12)).status == "done"


def test_empty_inbox_poll_does_not_load_crm_state(postgres_database, monkeypatch):
    """Idle polling must not load the whole CRM state (the O(N) hot path)."""
    import asyncio
    from types import SimpleNamespace
    from bot import storage
    from bot.config import settings
    from bot.crm_dialog_worker import process_next
    from bot.crm_repositories import CRMRepository
    from bot.crm_unit_of_work import PostgresStore

    _, factory = postgres_database
    with factory() as db:
        crm_db.Base.metadata.create_all(db.bind)
    monkeypatch.setattr(crm_engine, "_Session", factory)
    monkeypatch.setattr(crm_engine, "init_crm_db", lambda: None)
    monkeypatch.setattr(crm_engine, "crm_pg_enabled", lambda: True)
    monkeypatch.setattr(settings, "bot_token", "123:test")
    monkeypatch.setattr(settings, "crm_api_base_url", "")
    monkeypatch.setattr(settings, "crm_staff_from_db", False)
    st = PostgresStore()
    monkeypatch.setattr(storage, "store", st)
    with factory.begin() as db:
        CRMRepository(db).import_payload(CRMState().payload())

    def forbid_load(*args, **kwargs):
        raise AssertionError("empty inbox poll must not load CRM state")

    monkeypatch.setattr(CRMRepository, "load", forbid_load)
    assert asyncio.run(process_next(SimpleNamespace(), SimpleNamespace(id=123))) is False

