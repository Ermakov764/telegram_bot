"""Transactional CRM repository contracts, including rollback and replay."""
from copy import deepcopy

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from bot import crm_db
from services.crm.infrastructure.database import engine as crm_engine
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
    monkeypatch.setattr(crm_engine, "crm_pg_enabled", lambda: True)
    monkeypatch.setattr(crm_engine, "init_crm_db", lambda: None)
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


def test_unchanged_save_has_no_sql_and_does_not_change_timestamps(database):
    from sqlalchemy import event

    with database.begin() as db:
        CRMRepository(db).import_payload(sample())
    statements = []
    with database.begin() as db:
        repo = CRMRepository(db)
        loaded = repo.load()
        original = db.get(crm_db.ApplicationEntity, "app").updated_at
        def capture(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)
        event.listen(db.bind, "before_cursor_execute", capture)
        try:
            assert repo.save(loaded) is False
            assert not repo.changed
            assert statements == []
            loaded["roles"]["3"] = "executor"
            assert repo.save(loaded) is True
            assert db.get(crm_db.ApplicationEntity, "app").updated_at == original
            assert not any(sql.startswith("UPDATE crm_applications") for sql in statements)
        finally:
            event.remove(db.bind, "before_cursor_execute", capture)


def test_entity_sync_query_count_is_independent_of_row_count(database):
    from sqlalchemy import event
    from bot.crm_entities import _sync_entities
    from datetime import datetime, timezone

    records = [{"id": str(index), "customer_telegram_id": index, "status": "draft"} for index in range(100)]
    with database.begin() as db:
        _sync_entities(db, crm_db.ApplicationEntity, records, datetime.now(timezone.utc),
                       identity_field="customer_telegram_id", identity_default=0, default_status="draft")
    statements = []
    with database.begin() as db:
        def capture(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)
        event.listen(db.bind, "before_cursor_execute", capture)
        try:
            _sync_entities(db, crm_db.ApplicationEntity, records, datetime.now(timezone.utc),
                           identity_field="customer_telegram_id", identity_default=0, default_status="draft")
            db.flush()
            assert len(statements) == 1
            assert statements[0].startswith("SELECT")
        finally:
            event.remove(db.bind, "before_cursor_execute", capture)


def _two_application_payload():
    payload = sample()
    payload["applications"].append({"id": "app2", "customer_telegram_id": 2, "status": "draft"})
    payload["orders"].append({"id": "order2", "application_id": "app2", "status": "in_progress"})
    payload["work_tasks"].append({"id": "task2", "entity_id": "app2", "status": "queued"})
    return payload


def test_scoped_load_returns_only_scoped_entities(database):
    with database.begin() as db:
        CRMRepository(db).import_payload(_two_application_payload())
    with database() as db:
        loaded = CRMRepository(db).load(scope={"app"})
        assert [app["id"] for app in loaded["applications"]] == ["app"]
        assert [order["id"] for order in loaded["orders"]] == ["order"]
        assert [task["id"] for task in loaded["work_tasks"]] == ["task"]


def test_scoped_save_upserts_without_deleting_out_of_scope(database):
    with database.begin() as db:
        CRMRepository(db).import_payload(_two_application_payload())
    with database.begin() as db:
        repo = CRMRepository(db)
        loaded = repo.load(scope={"app"})
        loaded["applications"][0]["status"] = "closed"
        assert repo.save(loaded, scope={"app"}) is True
    with database() as db:
        assert db.get(crm_db.ApplicationEntity, "app").status == "closed"
        # The untouched application and its related rows survive a scoped save.
        assert db.get(crm_db.ApplicationEntity, "app2") is not None
        assert db.get(crm_db.OrderEntity, "order2") is not None
        assert db.get(crm_db.WorkTaskEntity, "task2") is not None


def test_scoped_save_can_add_entity_within_scope(database):
    with database.begin() as db:
        CRMRepository(db).import_payload(_two_application_payload())
    with database.begin() as db:
        repo = CRMRepository(db)
        loaded = repo.load(scope={"app"})
        loaded["orders"].append({"id": "order_new", "application_id": "app", "status": "in_progress"})
        assert repo.save(loaded, scope={"app"}) is True
    with database() as db:
        assert db.get(crm_db.OrderEntity, "order_new") is not None
        assert db.get(crm_db.ApplicationEntity, "app2") is not None
