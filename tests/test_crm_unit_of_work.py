"""Exercise runtime boundaries with fresh state on every transaction."""
import asyncio
from dataclasses import asdict

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from bot import crm_db, storage
from services.crm.infrastructure.database import engine as crm_engine
from bot.crm_core_models import CRMRevision
from bot.crm_repositories import CRMRepository
from bot.crm_unit_of_work import PostgresStore
from bot.domain_models import ApplicationDraft


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    from bot import crm_service_models  # noqa: F401

    engine = create_engine(f"sqlite:///{tmp_path / 'runtime.db'}")
    crm_db.Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(crm_engine, "_Session", factory)
    monkeypatch.setattr(crm_engine, "init_crm_db", lambda: None)
    monkeypatch.setattr(crm_engine, "crm_pg_enabled", lambda: True)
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
        assert db.get(CRMRevision, "primary").version == 4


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


def test_http_entrypoint_commits_and_replays_after_memory_cache_reset(runtime, monkeypatch):
    from fastapi.testclient import TestClient
    from bot import webapp_api, contract_api
    from bot.config import settings

    st, factory = runtime
    monkeypatch.setattr(webapp_api, "store", st)
    monkeypatch.setattr(contract_api, "store", st)
    monkeypatch.setattr(settings, "webapp_dev_bypass", True)
    monkeypatch.setattr(settings, "webapp_production", False)
    monkeypatch.setattr(settings, "manager_telegram_ids", "2")
    async def setup_roles():
        async with st.transaction():
            st.set_role(1, "customer")
    asyncio.run(setup_roles())
    headers = {"X-Dev-Customer-Id": "1", "Idempotency-Key": "durable-http-request"}
    body = {"work_type_code": "coursework", "work_type_name": "Курсовая", "topic": "Тема", "description": "ТЗ"}
    with TestClient(webapp_api.app) as client:
        first = client.post("/api/v1/applications", headers=headers, json=body)
        assert first.status_code == 201, first.text
        webapp_api._API_IDEMPOTENCY.clear()
        replay = client.post("/api/v1/applications", headers=headers, json=body)
        assert replay.status_code == 201, replay.text
        assert replay.json() == first.json()
        assert replay.headers["X-Idempotent-Replay"] == "1"
        conflict = client.post("/api/v1/applications", headers=headers, json={**body, "topic": "Другая"})
        assert conflict.status_code == 409, conflict.text
    with factory() as db:
        assert len(CRMRepository(db).load()["applications"]) == 1


def test_payment_confirmation_commits_receipt_ledger_and_event_together(runtime, monkeypatch):
    from fastapi.testclient import TestClient
    from bot import webapp_api, contract_api
    from bot.config import settings
    from bot.crm_core_models import FinancialOperation

    st, factory = runtime
    monkeypatch.setattr(webapp_api, "store", st)
    monkeypatch.setattr(contract_api, "store", st)
    monkeypatch.setattr(settings, "webapp_dev_bypass", True)
    monkeypatch.setattr(settings, "webapp_production", False)
    monkeypatch.setattr(settings, "manager_telegram_ids", "2")

    async def setup():
        async with st.transaction():
            st.set_role(1, "customer")
            st.set_role(2, "manager")
            application = st.applications["app"]
            application.status = "awaiting_payment"
            application.price_rub = 100
            application.manager_panel["owner_id"] = 2
            application.payment_schedule = [{"payment_code": "П1", "amount_rub": 100,
                                              "confirmed_amount_rub": 0, "status": "created"}]
            assert st.report_payment("app", receipt={"file_id": "receipt", "kind": "document"})
    asyncio.run(setup())
    with TestClient(webapp_api.app) as client:
        response = client.post("/api/v1/payments/app:П1/confirm",
                               headers={"X-Dev-Manager-Id": "2", "Idempotency-Key": "confirm-once"},
                               json={"confirmed_amount": 10000, "manager_comment": "Checked"})
        assert response.status_code == 200, response.text
    with factory() as db:
        payload = CRMRepository(db).load()
        assert payload["applications"][0]["status"] == "in_progress"
        assert len(payload["orders"]) == 1
        receipts = db.scalars(select(FinancialOperation).where(FinancialOperation.operation_type == "customer_receipt")).all()
        assert len(receipts) == 1
        assert receipts[0].body["amount_kopecks"] == 10000
        assert receipts[0].body["details"]["actor_id"] == 2
        assert len(db.scalars(select(crm_db.OwnerAnalyticsEventRow)).all()) == 1
        assert len(db.scalars(select(crm_db.OutboxRow).where(crm_db.OutboxRow.kind == "analytics")).all()) == 1


def test_payment_confirm_http_route_is_scoped_to_one_application(runtime, monkeypatch):
    """The first real scenario translated to ``transaction(scope=...)``.

    Confirming a payment through the manager Mini App route must load and
    persist only the affected application.  Other applications and their
    financial sources survive the scoped reconciliation untouched.
    """
    from fastapi.testclient import TestClient
    from bot import webapp_api
    from bot.config import settings
    from bot.crm_core_models import FinancialSource

    st, factory = runtime
    monkeypatch.setattr(webapp_api, "store", st)
    monkeypatch.setattr(settings, "webapp_dev_bypass", True)
    monkeypatch.setattr(settings, "webapp_production", False)
    monkeypatch.setattr(settings, "manager_telegram_ids", "2")

    async def setup():
        async with st.transaction():
            st.set_role(1, "customer")
            st.set_role(2, "manager")
            app = st.applications["app"]
            app.status = "awaiting_payment"
            app.price_rub = 100
            app.manager_panel["owner_id"] = 2
            app.payment_schedule = [{
                "payment_code": "П1", "amount_rub": 100,
                "confirmed_amount_rub": 0, "status": "created",
            }]
            assert st.report_payment("app", receipt={"file_id": "receipt", "kind": "document"})

            # An unrelated application with its own paid schedule: its financial
            # source must survive a scoped payment confirmation of ``app``.
            st.applications["app2"] = ApplicationDraft(id="app2", customer_telegram_id=1)
            st.applications["app2"].status = "in_progress"
            st.applications["app2"].payment_schedule = [
                {"amount_rub": 50, "confirmed_amount_rub": 50, "status": "paid"}
            ]
            st.save()
    asyncio.run(setup())

    with factory() as db:
        before = db.scalars(select(FinancialSource)).all()
        assert len(before) == 1
        assert before[0].body.get("application_id") == "app2"

    with TestClient(webapp_api.app) as client:
        response = client.post(
            "/api/manager/applications/app/payment/confirm",
            headers={"X-Dev-Manager-Id": "2", "Idempotency-Key": "scoped-confirm"},
            json={"receipt_version": "", "actualAmount": 100, "bankConfirmed": True},
        )
        assert response.status_code == 200, response.text

    with factory() as db:
        payload = CRMRepository(db).load()
        apps = {row["id"]: row for row in payload["applications"]}
        assert apps["app"]["status"] == "in_progress"
        # The out-of-scope application and its schedule survive untouched.
        assert apps["app2"] is not None
        assert apps["app2"]["payment_schedule"] == [
            {"amount_rub": 50, "confirmed_amount_rub": 50, "status": "paid"}
        ]
        sources = db.scalars(select(FinancialSource)).all()
        source_apps = {source.body.get("application_id") for source in sources}
        assert source_apps == {"app", "app2"}


def test_customer_menu_flags_survive_transaction_boundaries(runtime):
    st, _ = runtime

    async def scenario():
        async with st.transaction():
            st.customer_menu_ephemeral[1] = True
            st.customer_menu_dismiss_on_nav[1] = True
            st.customer_menu_badge_shown[1] = 3
        async with st.transaction():
            assert st.customer_menu_ephemeral[1] is True
            assert st.customer_menu_dismiss_on_nav[1] is True
            assert st.customer_menu_badge_shown[1] == 3
    asyncio.run(scenario())


def test_caught_nested_failure_rolls_back_outer_changes(runtime):
    st, factory = runtime

    async def scenario():
        async with st.transaction():
            st.applications["app"].topic = "outer change"
            with pytest.raises(ValueError, match="nested failure"):
                async with st.transaction():
                    st.set_role(7, "manager")
                    crm_db.enqueue_outbox("app", {"id": "nested-notice", "kind": "text"})
                    raise ValueError("nested failure")
            st.applications["app"].description = "after caught failure"
        async with st.transaction():
            assert st.applications["app"].topic == ""
            assert st.applications["app"].description == ""
            assert st.roles == {}
    asyncio.run(scenario())
    with factory() as db:
        assert db.get(crm_db.OutboxRow, "nested-notice") is None


def test_background_task_opens_new_session_after_parent_commit(runtime):
    from bot.crm_transactions import current_session

    st, _ = runtime

    async def scenario():
        ready = asyncio.Event()

        async def background(parent_session):
            await ready.wait()
            assert current_session() is None
            async with st.transaction():
                assert current_session() is not parent_session
                assert st.get_role(7) == "manager"
                st.set_role(8, "executor")

        async with st.transaction():
            st.set_role(7, "manager")
            task = asyncio.create_task(background(current_session()))
        ready.set()
        await task
        async with st.transaction():
            assert st.get_role(8) == "executor"
    asyncio.run(scenario())


def test_offer_entrypoint_queues_atomically_and_reconciles_delivery(runtime, monkeypatch):
    from bot import executor_offers, webapp_auth
    from bot.config import settings
    from bot.domain_models import OrderDraft
    from bot.notification_queue import NotificationJob, claim_one, finish

    st, factory = runtime
    monkeypatch.setattr(executor_offers, "store", st)
    monkeypatch.setattr(webapp_auth, "is_executor", lambda uid: False)
    monkeypatch.setattr(settings, "executor_telegram_ids", "7")

    class OfflineBot:
        async def send_message(self, *args, **kwargs):
            raise AssertionError("Network call inside producer transaction")

    async def scenario():
        async with st.transaction():
            st.orders["order"] = OrderDraft(id="order", application_id="app", customer_telegram_id=1)
            st.executor_offers.append({"id": "offer", "order_id": "order",
                                       "executor_telegram_id": 7, "status": "pending"})
            await executor_offers.notify_pending_offers(OfflineBot(), st.executor_offers)
            await executor_offers.notify_pending_offers(OfflineBot(), st.executor_offers)
        claim = claim_one()
        assert claim[0] == "executor-offer:offer"
        assert finish(claim[0], claim[1], message_id=42)
        async with st.transaction():
            await executor_offers.notify_pending_offers(OfflineBot(), st.executor_offers)
            assert st.executor_offers[0]["notified_at"]
        with factory() as db:
            assert len(db.scalars(select(NotificationJob)).all()) == 1
    asyncio.run(scenario())


def test_manager_events_wait_for_delivery_and_cancel_previous_recipient(runtime, monkeypatch):
    from bot import manager_delivery
    from bot.config import settings
    from bot.notification_queue import NotificationJob, claim_one, finish

    st, factory = runtime
    monkeypatch.setattr(type(settings), "manager_ids", lambda self: {2, 3})
    monkeypatch.setattr(settings, "manager_telegram_ids", "2,3")
    monkeypatch.setattr(manager_delivery, "manager_recipients_for_application",
                        lambda app: [app.manager_panel["owner_id"]])

    class OfflineBot:
        async def send_message(self, *args, **kwargs):
            raise AssertionError("Network inside CRM transaction")

    async def scenario():
        async with st.transaction():
            app = st.applications["app"]
            app.manager_panel["owner_id"] = 2
            event = manager_delivery.queue_manager_event(app, key="test", text="Message", file_id="photo", content_kind="photo")
            event_id = event["id"]
            await manager_delivery.flush_manager_events(OfflineBot())
            assert st.manager_notifications[0]["sent_to"] == []
        async with st.transaction():
            st.applications["app"].manager_panel["owner_id"] = 3
            await manager_delivery.flush_manager_events(OfflineBot())
        with factory() as db:
            assert db.get(NotificationJob, f"manager-event:{event_id}:2").status == "cancelled"
        claim = claim_one()
        assert claim[2]["chat_id"] == 3
        assert claim[2]["method"] == "send_photo"
        assert finish(claim[0], claim[1], message_id=42)
        async with st.transaction():
            await manager_delivery.flush_manager_events(OfflineBot())
            assert st.manager_notifications == []
    asyncio.run(scenario())


def test_payment_card_entrypoint_queues_without_network(runtime):
    from bot.customer_payment_webapp import upsert_customer_payment_notice
    from bot.notification_queue import NotificationJob

    st, factory = runtime

    class OfflineBot:
        async def send_message(self, *args, **kwargs):
            raise AssertionError("Network inside CRM transaction")

    async def scenario():
        async with st.transaction():
            app = st.applications["app"]
            app.manager_panel["customer_payment_notice_mid"] = 42
            await upsert_customer_payment_notice(OfflineBot(), app, "Payment due")
            await upsert_customer_payment_notice(OfflineBot(), app, "Payment due")
        with factory() as db:
            jobs = db.scalars(select(NotificationJob)).all()
            assert len(jobs) == 1
            assert jobs[0].payload["message_id"] == 42
            assert jobs[0].payload["method"] == "upsert_card"
    asyncio.run(scenario())


def test_outbox_receipt_and_quote_wait_for_queue_delivery(runtime, monkeypatch):
    from bot.config import settings
    from bot.crm_outbox import append_manager_outbox
    from bot.manager_outbox_delivery import flush_outbox
    from bot.notification_queue import NotificationJob, claim_one, finish

    st, factory = runtime
    monkeypatch.setattr(settings, "manager_telegram_ids", "7")

    async def scenario():
        async with st.transaction():
            app = st.applications["app"]
            append_manager_outbox(app, kind="receipt", recipient=7, receipt={"file_id": "receipt"}, text="Receipt")
            append_manager_outbox(app, kind="quote", recipient=1, text="Quote")
            await flush_outbox(st, app)
            assert all(event["pending"] for event in app.manager_panel["outbox"])
        with factory() as db:
            jobs = db.scalars(select(NotificationJob)).all()
            assert {row.payload["method"] for row in jobs} == {"send_document", "upsert_card"}
        for _ in range(2):
            claim = claim_one()
            assert finish(claim[0], claim[1], message_id=42)
        async with st.transaction():
            await flush_outbox(st, st.applications["app"])
            assert all(not event["pending"] for event in st.applications["app"].manager_panel["outbox"])
    asyncio.run(scenario())


def test_executor_card_preserves_delivery_ack_and_assignment(runtime, monkeypatch):
    from bot import executor_notify
    from bot.config import settings
    from bot.crm_transactions import current_session
    from bot.domain_models import OrderDraft
    from bot.notification_queue import claim_one, finish

    st, _ = runtime
    monkeypatch.setattr(executor_notify, "store", st)
    monkeypatch.setattr(settings, "executor_telegram_ids", "7,8")

    async def scenario():
        async with st.transaction():
            order = OrderDraft(id="order", application_id="app", customer_telegram_id=1,
                               executor_telegram_id=7, executor_notice_message_id=19)
            st.orders[order.id] = order
            st.executor_messages.append({"id": "message", "order_id": order.id, "text": "Hello"})
            executor_notify._queue_executor_card(current_session(), order, 7, st.executor_messages, "Hello", None)
            assert not st.executor_messages[0].get("executor_notified")
        claim = claim_one()
        assert claim[2]["message_id"] == 19
        finish(claim[0], claim[1], message_id=19)
        async with st.transaction():
            order = st.orders["order"]
            executor_notify._queue_executor_card(current_session(), order, 7, st.executor_messages, "Hello", None)
            assert st.executor_messages[0]["executor_notified"]
            assert st.executor_messages[0]["notification_message_id"] == 19
            order.executor_telegram_id = 8
            order.assignment_version += 1
            order.executor_notice_message_id = None
            executor_notify._queue_executor_card(current_session(), order, 8, st.executor_messages, "New assignment", None)
        claim = claim_one()
        assert claim[2]["chat_id"] == 8
        assert claim[2]["message_id"] is None

    asyncio.run(scenario())


def test_unrelated_write_does_not_load_or_replace_conversations(runtime):
    from sqlalchemy import event

    st, factory = runtime

    async def seed():
        async with st.transaction():
            st.manager_inbox = [{"id": "manager", "text": "Keep"}]
            st.executor_messages = [{"id": "executor", "text": "Keep"}]
            st.customer_inbox = {7: [{"id": "customer", "text": "Keep"}]}
    asyncio.run(seed())
    engine = factory.kw["bind"]
    statements = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    async def modify():
        async with st.transaction():
            st.set_role(7, "manager")

    event.listen(engine, "before_cursor_execute", capture)
    try:
        asyncio.run(modify())
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert not any("crm_conversation_records" in sql for sql in statements)
    with factory() as db:
        payload = CRMRepository(db).load()
        assert payload["manager_inbox"][0]["id"] == "manager"
        assert payload["executor_messages"][0]["id"] == "executor"
        assert payload["customer_inbox"]["7"][0]["id"] == "customer"


def test_deferred_conversation_mutations_and_full_export(runtime):
    st, factory = runtime

    async def scenario():
        async with st.transaction():
            st.manager_inbox.append({"id": "manager", "text": "Original"})
            st.executor_messages.append({"id": "executor", "text": "Keep"})
        async with st.transaction():
            assert st.manager_inbox[0]["text"] == "Original"
            st.manager_inbox[0]["text"] = "Changed"
            st.customer_inbox.setdefault(7, []).append({"id": "customer", "text": "New"})
            st.save()
        async with st.transaction():
            st.manager_inbox = []
        async with st.transaction() as work:
            exported = work.state.payload()
            assert exported["manager_inbox"] == []
            assert exported["executor_messages"][0]["text"] == "Keep"
            assert exported["customer_inbox"]["7"][0]["text"] == "New"
    asyncio.run(scenario())
    with factory() as db:
        assert CRMRepository(db).load()["manager_inbox"] == []


def _seed_two_paid_applications(runtime):
    from bot.domain_models import ApplicationDraft

    st, _ = runtime

    async def seed():
        async with st.transaction():
            st.applications["app2"] = ApplicationDraft(id="app2", customer_telegram_id=2)
            st.applications["app"].payment_schedule = [
                {"amount_rub": 100, "confirmed_amount_rub": 100, "status": "paid"}]
            st.applications["app2"].payment_schedule = [
                {"amount_rub": 50, "confirmed_amount_rub": 50, "status": "paid"}]
            st.save()
    asyncio.run(seed())
    return st


def test_scoped_transaction_reconciles_only_scoped_financial_facts(runtime):
    from bot.crm_core_models import FinancialSource

    st, factory = runtime
    _seed_two_paid_applications(runtime)
    with factory() as db:
        assert len(db.scalars(select(FinancialSource)).all()) == 2

    async def scoped():
        async with st.transaction(scope={"app"}):
            st.applications["app"].topic = "scoped change"
            st.save()
    asyncio.run(scoped())

    with factory() as db:
        # The out-of-scope application and its financial source survive.
        assert db.get(crm_db.ApplicationEntity, "app2") is not None
        assert len(db.scalars(select(FinancialSource)).all()) == 2
        assert db.get(crm_db.ApplicationEntity, "app").body["topic"] == "scoped change"


def test_scoped_transaction_still_guards_scoped_financial_immutability(runtime):
    from bot.domain_errors import DomainError

    st, _ = runtime
    _seed_two_paid_applications(runtime)

    async def scoped():
        with pytest.raises(DomainError, match="Нельзя удалить проведённую"):
            async with st.transaction(scope={"app"}):
                st.applications["app"].payment_schedule = []
                st.save()
    asyncio.run(scoped())
