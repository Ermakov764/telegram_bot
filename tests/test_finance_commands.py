"""Payment commands commit notification intent without constructing a Telegram client."""
import asyncio
from dataclasses import asdict
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from bot import crm_db, storage
from services.crm.infrastructure.database import engine as crm_engine
from bot.crm_core_models import NotificationJob
from bot.crm_repositories import CRMRepository
from bot.crm_unit_of_work import PostgresStore
from bot.domain_errors import DomainError
from bot.domain_models import ApplicationDraft
from services.crm.modules.finance.payments import confirm_payment, reject_payment


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'crm.db'}")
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


async def prepare(st):
    async with st.transaction():
        st.roles.update({1: "customer", 2: "manager"})
        st.submit_application("app")
        assert st.claim_application("app", 2)[0]
        st.set_quoted("app", 1000, payment_requisites="Test bank")
        app = st.report_payment("app", receipt={"file_id": "receipt", "kind": "document"})
        return {
            "receiptVersion": app.payment_receipt_version,
            "actualAmount": app.amount_due(),
            "bankConfirmed": True,
            "reason": "Поступление не найдено",
        }


@pytest.mark.parametrize("command,outcome", [(confirm_payment, "confirmed"), (reject_payment, "rejected")])
def test_commands_and_outbox_share_transaction(runtime, command, outcome):
    st, factory = runtime

    async def run():
        payload = await prepare(st)
        with pytest.raises(RuntimeError, match="rollback"):
            async with st.transaction():
                command(st, "app", 2, payload)
                raise RuntimeError("rollback")
        with factory() as db:
            assert db.scalars(select(crm_db.OutboxRow).where(crm_db.OutboxRow.kind == "payment_decision")).all() == []
        async with st.transaction():
            assert st.has_open_payment_verify("app")
            app = command(st, "app", 2, payload)
            assert app.manager_panel["outbox"][-1]["outcome"] == outcome
        with factory() as db:
            assert len(db.scalars(select(crm_db.OutboxRow).where(crm_db.OutboxRow.kind == "payment_decision")).all()) == 1
        async with st.transaction():
            with pytest.raises(DomainError):
                command(st, "app", 2, payload)
        with factory() as db:
            assert len(db.scalars(select(crm_db.OutboxRow).where(crm_db.OutboxRow.kind == "payment_decision")).all()) == 1

    asyncio.run(run())


def test_payment_decision_is_queued_then_delivered_outside_crm(runtime):
    from bot.crm_transactions import current_session
    from bot.manager_outbox_delivery import flush_outbox
    from bot.notification_queue import deliver_notifications

    st, factory = runtime

    class Telegram:
        async def send_message(self, **payload):
            assert current_session() is None
            assert "Оплата подтверждена" in payload["text"]
            assert payload["chat_id"] == 1
            from types import SimpleNamespace
            return SimpleNamespace(message_id=55)

    async def run():
        payload = await prepare(st)
        async with st.transaction():
            app = confirm_payment(st, "app", 2, payload)
            unavailable = AsyncMock()
            await flush_outbox(st, app, unavailable)
            await flush_outbox(st, app, unavailable)
            unavailable.send_message.assert_not_awaited()
        with factory() as db:
            assert len(db.scalars(select(NotificationJob)).all()) == 1
        assert await deliver_notifications(Telegram()) == 1
        async with st.transaction():
            app = st.applications["app"]
            await flush_outbox(st, app)
            assert app.manager_panel["outbox"][-1]["pending"] is False

    asyncio.run(run())


def test_payment_command_rejects_stale_receipt_and_wrong_manager(runtime):
    st, factory = runtime

    async def run():
        payload = await prepare(st)
        async with st.transaction():
            with pytest.raises(DomainError):
                confirm_payment(st, "app", 3, payload)
            with pytest.raises(DomainError):
                confirm_payment(st, "app", 2, {**payload, "receiptVersion": "stale"})
            assert st.has_open_payment_verify("app")
        with factory() as db:
            assert db.scalars(select(crm_db.OutboxRow).where(crm_db.OutboxRow.kind == "payment_decision")).all() == []

    asyncio.run(run())
