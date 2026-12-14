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
    monkeypatch.setattr(crm_db, "init_crm_db", lambda: None)
    monkeypatch.setattr(crm_db, "crm_pg_enabled", lambda: True)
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
    monkeypatch.setattr(crm_db, "_Session", factory)
    monkeypatch.setattr(crm_db, "init_crm_db", lambda: None)
    monkeypatch.setattr(crm_db, "crm_pg_enabled", lambda: True)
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
    monkeypatch.setattr(crm_db, "_Session", factory)
    monkeypatch.setattr(crm_db, "init_crm_db", lambda: None)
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
    monkeypatch.setattr(crm_db, "_Session", factory)
    monkeypatch.setattr(crm_db, "init_crm_db", lambda: None)
    monkeypatch.setattr(crm_db, "crm_pg_enabled", lambda: True)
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
    monkeypatch.setattr(crm_db, "_Session", factory)
    monkeypatch.setattr(crm_db, "init_crm_db", lambda: None)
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
