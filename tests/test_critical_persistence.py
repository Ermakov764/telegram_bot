"""Failure-injection regressions for durable analytics and CRM writes."""
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from bot import crm_db, owner_events, storage
from services.crm.infrastructure.database import engine as crm_engine


@pytest.fixture
def analytics_database(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'analytics.db'}")
    crm_db.Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(crm_engine, "session", factory)
    monkeypatch.setattr(owner_events, "_db_ready", lambda: True)
    yield factory
    engine.dispose()


def test_aggregation_failure_preserves_raw_event_and_cache(analytics_database):
    row = {"event_id": "historical", "event_name": "screen_opened", "origin": "frontend",
           "occurred_at": "2020-01-01T00:00:00+00:00", "received_at": "2020-01-01T00:00:00+00:00"}
    owner_events.persist_event(row)
    st = SimpleNamespace(owner_events=[row], owner_settings={})
    with patch.object(owner_events, "rebuild_daily_aggregates", side_effect=RuntimeError("aggregation failed")):
        with pytest.raises(RuntimeError, match="aggregation failed"):
            owner_events.apply_retention(st, force=True)
    with analytics_database() as db:
        assert db.scalar(select(func.count()).select_from(crm_db.OwnerAnalyticsEventRow)) == 1
        assert db.scalar(select(func.count()).select_from(crm_db.OwnerAnalyticsDailyRow)) == 0
    assert st.owner_events == [row]


def test_event_failure_does_not_acknowledge_or_evict_cache():
    st = SimpleNamespace(owner_events=[{"event_id": "previous"}])
    with patch.object(owner_events, "persist_event", side_effect=RuntimeError("database unavailable")):
        with pytest.raises(RuntimeError, match="database unavailable"):
            owner_events._append_event(st, {"event_id": "new"})
    assert st.owner_events == [{"event_id": "previous"}]


def test_crm_write_failure_propagates_before_json_replace(tmp_path, monkeypatch):
    st = object.__new__(storage.MemoryStore)
    storage.CRMState.__init__(st)
    monkeypatch.setattr(st, "_payload_core", lambda: {})
    monkeypatch.setattr(st, "_payload_executor_owner", lambda: {})
    monkeypatch.setattr(st, "_payload_audit", lambda: {})
    target = tmp_path / "store.json"
    target.write_text('{"previous": true}')
    monkeypatch.setattr(storage, "DATA_FILE", target)
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path)
    with patch("bot.crm_store.sync_payload", side_effect=RuntimeError("database unavailable")):
        with pytest.raises(RuntimeError, match="database unavailable"):
            st.save()
    assert target.read_text() == '{"previous": true}'


def test_emergency_revocation_works_with_active_assignments(analytics_database, monkeypatch):
    from bot import staff_access, staff_registry
    from bot.config import settings

    monkeypatch.setattr(crm_engine, "crm_pg_enabled", lambda: True)
    monkeypatch.setattr(crm_engine, "init_crm_db", lambda: None)
    monkeypatch.setattr(staff_access, "is_owner", lambda uid: uid == 1)
    monkeypatch.setattr(staff_access, "_active_work", lambda uid, role: 5)
    monkeypatch.setattr(settings, "crm_staff_from_db", False)
    monkeypatch.setattr(settings, "manager_telegram_ids", "2")
    with analytics_database() as db:
        db.add(crm_db.StaffGrantRow(telegram_id=2, role="manager", state="active",
                                  version=1, issued_by=1, updated_at=staff_access._now()))
        db.commit()
    result = staff_access.change_staff_access(actor_id=1, telegram_id=2, role="manager",
                                              action="revoke", reason="Account compromised", expected_version=1)
    assert result["state"] == "revoked"
    assert 2 not in settings.manager_ids()
    assert staff_registry.filter_revoked_ids({2}, "manager") == set()
    with analytics_database() as db:
        assert db.scalar(select(func.count()).select_from(crm_db.StaffAuditRow)) == 1
    with pytest.raises(staff_access.StaffAccessError, match="Данные изменились"):
        staff_access.change_staff_access(actor_id=1, telegram_id=2, role="manager",
                                        action="revoke", reason="Retry", expected_version=1)


def test_redistribution_queue_contains_revoked_manager_and_clears_after_transfer(analytics_database, monkeypatch):
    from bot import staff_access, admin_panel_list, admin_panel_support
    from bot.config import settings
    from bot.domain_models import ApplicationDraft, OrderDraft

    monkeypatch.setattr(crm_engine, "crm_pg_enabled", lambda: True)
    monkeypatch.setattr(crm_engine, "init_crm_db", lambda: None)
    monkeypatch.setattr(staff_access, "is_owner", lambda uid: uid == 1)
    monkeypatch.setattr(settings, "crm_staff_from_db", False)
    monkeypatch.setattr(settings, "manager_telegram_ids", "2,3")
    st = storage.CRMState()
    monkeypatch.setattr(storage, "store", st)
    app = ApplicationDraft(id="owned", customer_telegram_id=9, status="in_progress")
    app.manager_panel["owner_id"] = 2
    st.applications[app.id] = app
    st.orders["order"] = OrderDraft(id="order", application_id=app.id,
                                    customer_telegram_id=9, manager_telegram_id=2, status="in_progress")
    st.applications["free"] = ApplicationDraft(id="free", customer_telegram_id=8, status="awaiting_price")
    with analytics_database.begin() as db:
        db.add(crm_db.StaffGrantRow(telegram_id=2, role="manager", state="active",
                                  version=1, issued_by=1, updated_at=staff_access._now()))
    staff_access.change_staff_access(actor_id=1, telegram_id=2, role="manager",
                                     action="suspend", reason="Emergency", expected_version=1)
    result = admin_panel_list.list_admin_rows(st, manager_id="orphan")
    assert [row["id"] for row in result["rows"]] == ["owned"]
    assert result["counts"]["orphan"] == 1
    assert result["rows"][0]["managerId"] == "2"
    app.manager_panel["admin_orphan"] = True
    admin_panel_support.admin_reassign(app, to_id=3, from_id=2, reason="Replacement", actor_id=1)
    result = admin_panel_list.list_admin_rows(st, manager_id="orphan")
    assert result["rows"] == []
    assert result["counts"]["orphan"] == 0
    assert st.orders["order"].manager_telegram_id == 3
    assert app.manager_panel["transfers"][-1]["from"] == 2
