"""Exercise runtime boundaries with fresh state on every transaction."""
import asyncio
from dataclasses import asdict

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from bot import crm_db, storage
from bot.crm_core_models import CRMRevision
from bot.crm_repositories import CRMRepository
from bot.crm_unit_of_work import PostgresStore
from bot.domain_models import ApplicationDraft


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'runtime.db'}")
    crm_db.Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(crm_db, "_Session", factory)
    monkeypatch.setattr(crm_db, "init_crm_db", lambda: None)
    monkeypatch.setattr(crm_db, "crm_pg_enabled", lambda: True)
    st = PostgresStore()
    monkeypatch.setattr(storage, "store", st)
    payload = storage.CRMState().payload()
    payload["applications"] = [asdict(ApplicationDraft(id="app", customer_telegram_id=1))]
    with factory.begin() as db:
        CRMRepository(db).import_payload(payload)
    yield st, factory
    engine.dispose()


def test_runtime_rolls_back_state_analytics_and_outbox(runtime):
    from bot.owner_events import record_domain_event

    st, factory = runtime

    async def scenario():
        with pytest.raises(RuntimeError, match="injected"):
            async with st.transaction():
                st.applications["app"].topic = "discarded"
                st.save()
                record_domain_event(st, event_name="application_submitted", request_key="app")
                crm_db.enqueue_outbox("app", {"id": "notice", "kind": "text"})
                raise RuntimeError("injected")
        async with st.transaction():
            assert st.applications["app"].topic == ""
            assert st.owner_events == []
        with pytest.raises(RuntimeError, match="active unit"):
            _ = st.applications
    asyncio.run(scenario())
    with factory() as db:
        assert db.get(crm_db.OutboxRow, "notice") is None
        assert db.scalars(select(crm_db.OwnerAnalyticsEventRow)).all() == []


def test_concurrent_operations_reload_committed_state(runtime):
    st, factory = runtime

    async def increment():
        async with st.transaction():
            before = st.applications["app"].customer_unread_manager
            await asyncio.sleep(0.01)
            st.applications["app"].customer_unread_manager = before + 1
            st.save()

    async def scenario():
        await asyncio.gather(increment(), increment(), increment())
        async with st.transaction() as work:
            assert st.applications["app"].customer_unread_manager == 3
            st.applications["app"].topic = "HTTP error rollback"
            work.rollback_only = True
        async with st.transaction():
            assert st.applications["app"].topic == ""
    asyncio.run(scenario())
    with factory() as db:
        assert db.get(CRMRevision, "primary").version == 5


def test_helper_save_preserves_single_outer_commit(runtime):
    st, factory = runtime

    async def scenario():
        async with st.transaction():
            st.set_role(7, "customer")
            st.set_role(8, "executor")
            with factory() as reader:
                assert CRMRepository(reader).load()["roles"] == {}
        async with st.transaction():
            assert st.get_role(7) == "customer"
            assert st.get_role(8) == "executor"
    asyncio.run(scenario())


def test_http_replay_commits_and_rolls_back_with_business_state(runtime):
    from bot.crm_idempotency import load_response, save_response
    from bot.domain_errors import DomainError

    st, _ = runtime
    fallback = {}
    response = (200, b'{"ok":true}', "application/json", {"actor_id": 7})

    async def scenario():
        async with st.transaction() as work:
            save_response("request", "first", response, fallback)
            work.rollback_only = True
        async with st.transaction():
            assert load_response("request", "first", fallback) is None
            save_response("request", "first", response, fallback)
        async with st.transaction():
            assert load_response("request", "first", fallback) == response
            with pytest.raises(DomainError):
                load_response("request", "changed", fallback)
        assert fallback == {}
    asyncio.run(scenario())


def test_analytics_outbox_survives_failed_delivery_and_replays(runtime, monkeypatch):
    from bot import owner_events
    from bot.analytics_delivery import deliver_pending

    st, factory = runtime

    async def scenario():
        async with st.transaction():
            event = owner_events.record_domain_event(st, event_name="application_submitted", request_key="app")
        with factory() as db:
            assert db.get(crm_db.OutboxRow, "analytics:" + event["event_id"]).status == "pending"
        original = owner_events.persist_event
        with monkeypatch.context() as patch:
            patch.setattr(owner_events, "persist_event", lambda row: (_ for _ in ()).throw(RuntimeError("projection unavailable")))
            with pytest.raises(RuntimeError, match="projection unavailable"):
                async with st.transaction():
                    deliver_pending()
        monkeypatch.setattr(owner_events, "persist_event", original)
        async with st.transaction():
            assert deliver_pending() == 1
            assert deliver_pending() == 0
        with factory() as db:
            assert db.get(crm_db.OutboxRow, "analytics:" + event["event_id"]).status == "completed"
            assert len(db.scalars(select(crm_db.OwnerAnalyticsEventRow)).all()) == 1
    asyncio.run(scenario())
