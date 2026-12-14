"""Historical actor attribution and immutable financial corrections."""
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from bot import crm_db
from bot.crm_core_models import FinancialOperation, FinancialPosting
from bot.crm_financial_registry import synchronize
from bot.domain_models import ApplicationDraft
from bot.owner_team_analytics import team_analytics
from bot.payment_facts import receipt_facts
from bot.storage import CRMState


DATE = "2026-12-10T12:00:00+00:00"


def history():
    st = CRMState()
    app = ApplicationDraft(id="app", customer_telegram_id=9, created_at=DATE,
                           status="in_progress", manager_panel={"owner_id": 2}, topic="Work")
    app.payment_schedule = [{"amount_rub": 100, "confirmed_amount_rub": 100, "paid_at": DATE,
                             "confirmed_history": [{"amount_rub": 40, "applied_rub": 40, "manager_id": 1, "at": DATE},
                                                   {"amount_rub": 80, "applied_rub": 60, "manager_id": 2, "at": DATE}]}]
    st.applications[app.id] = app
    st.audit_log = [{"action": "application.accepted", "entity_id": app.id, "actor_id": 1, "created_at": DATE},
                    {"action": "application.quote_created", "entity_id": app.id, "actor_id": 1, "created_at": DATE}]
    st.owner_accruals = [{"id": "commission", "manager_id": 1, "amount_kopecks": 1000, "created_at": DATE}]
    return st


def test_transfer_preserves_actors_and_includes_overpayment():
    st = history()
    facts = receipt_facts(st.applications["app"])
    assert sum(row["amount_kopecks"] for row in facts) == 12000
    before = team_analytics(st, date_from="2026-12-01", date_to="2026-12-31")
    st.applications["app"].manager_panel["owner_id"] = 3
    after = team_analytics(st, date_from="2026-12-01", date_to="2026-12-31")
    old = {row["id"]: row for row in before["rows"]}
    new = {row["id"]: row for row in after["rows"]}
    for manager in (1, 2):
        for field in ("applications", "quotes", "receipts_rub", "paid_orders", "accruals_rub"):
            assert old[manager][field] == new[manager][field]
    assert new[1]["receipts_rub"] == 40
    assert new[2]["receipts_rub"] == 80
    assert new[1]["applications"] == new[1]["quotes"] == 1
    assert new[1]["accruals_rub"] == 10
    assert new[3]["active_now"] == 1


def test_registry_posts_once_and_corrections_reverse_original(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'ledger.db'}")
    crm_db.Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    st = history()
    with factory.begin() as db:
        synchronize(db, st)
        synchronize(db, st)
        assert len(db.scalars(select(FinancialOperation)).all()) == 3
        st.owner_accruals[0]["amount_kopecks"] = 800
        synchronize(db, st)
        operations = db.scalars(select(FinancialOperation)).all()
        assert len(operations) == 5
        assert operations[2].body["amount_kopecks"] == 1000
        postings = db.scalars(select(FinancialPosting)).all()
        assert sum(row.amount_kopecks * (1 if row.side == "debit" else -1) for row in postings) == 0
        payable = sum(row.amount_kopecks * (1 if row.side == "credit" else -1)
                      for row in postings if row.account == "manager_payable")
        assert payable == 800
    engine.dispose()
