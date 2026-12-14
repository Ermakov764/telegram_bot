"""Failure-injection regressions for durable analytics and CRM writes."""
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from bot import crm_db, owner_events, storage


@pytest.fixture
def analytics_database(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'analytics.db'}")
    crm_db.Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(crm_db, "session", factory)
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
