"""Transactional CRM repository contracts, including rollback and replay."""
from copy import deepcopy

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from bot import crm_db
from bot.crm_core_models import FinancialOperation, FinancialPosting, StageRecord
from bot.crm_repositories import CRMRepository, FinancialLedger
from bot.crm_transactions import bind_session
from bot.domain_errors import DomainError


@pytest.fixture
def database(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'crm.db'}")
    crm_db.Base.metadata.create_all(engine)
    yield sessionmaker(engine, expire_on_commit=False)
    engine.dispose()


def sample():
    return {
        "applications": [{"id": "app", "customer_telegram_id": 1, "status": "in_progress",
                          "payment_stages": [{"amount_rub": 100, "status": "paid"}],
                          "payment_schedule": [{"amount_rub": 100, "status": "confirmed"}]}],
        "orders": [{"id": "order", "application_id": "app", "status": "in_progress"}],
        "work_tasks": [{"id": "task", "entity_id": "app", "status": "claimed"}],
        "manager_inbox": [{"msg_id": "message", "application_id": "app", "text": "hello"}],
        "executor_messages": [], "customer_inbox": {"1": [{"id": "notice", "text": "hello"}]},
        "roles": {"1": "customer"},
    }


def test_normalized_roundtrip_and_repeatable_import(database):
    payload = sample()
    with database.begin() as db:
        repo = CRMRepository(db)
        assert repo.import_payload(payload)
        assert repo.load() == payload
        assert not repo.import_payload(payload)
        changed = deepcopy(payload)
        changed["roles"]["2"] = "manager"
        with pytest.raises(DomainError):
            repo.import_payload(changed)
    with database() as db:
        assert db.scalar(select(func.count()).select_from(StageRecord)) == 2
        assert "payment_stages" not in db.get(crm_db.ApplicationEntity, "app").body


def test_helper_commit_cannot_escape_outer_rollback(database, monkeypatch):
    monkeypatch.setattr(crm_db, "crm_pg_enabled", lambda: True)
    monkeypatch.setattr(crm_db, "init_crm_db", lambda: None)
    with pytest.raises(RuntimeError):
        with database.begin() as db, bind_session(db):
            CRMRepository(db).import_payload(sample())
            crm_db.enqueue_outbox("app", {"id": "event", "kind": "text"})
            with crm_db.session() as borrowed:
                borrowed.commit()
            assert db.get(crm_db.OutboxRow, "event") is not None
            raise RuntimeError("crash before commit")
    with database() as db:
        assert db.get(crm_db.ApplicationEntity, "app") is None
        assert db.get(crm_db.OutboxRow, "event") is None


def test_financial_journal_is_balanced_and_idempotent(database):
    arguments = dict(source_key="payment:app:0", operation_type="customer_payment",
                     debit="cash", credit="customer_receivables", amount_kopecks=10000,
                     occurred_at="2026-12-14T12:00:00+00:00", application_id="app")
    with database.begin() as db:
        ledger = FinancialLedger(db)
        first = ledger.post(**arguments)
        assert ledger.post(**arguments) == first
        with pytest.raises(DomainError):
            ledger.post(**{**arguments, "amount_kopecks": 20000})
    with database() as db:
        assert db.scalar(select(func.count()).select_from(FinancialOperation)) == 1
        postings = db.scalars(select(FinancialPosting)).all()
        assert len(postings) == 2
        assert sum(row.amount_kopecks * (1 if row.side == "debit" else -1) for row in postings) == 0
