#!/usr/bin/env python3
"""Regression checks for marketing cohort semantics, product funnel and event storage."""

from __future__ import annotations

import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bot.storage as storage
from bot import crm_db, owner_analytics
from services.crm.infrastructure.database import engine as crm_engine
from bot.config import settings
from bot.owner_events import (
    apply_retention,
    load_events_for_period,
    record_domain_event,
    record_product_event,
    resolve_start,
    visitor_key,
)
from bot.storage import ApplicationDraft


def _campaign(st, cid: str, code: str) -> None:
    st.owner_campaigns.append({
        "id": cid, "name": cid, "code": code, "state": "active", "platform": "VK",
    })
    st.owner_campaign_links.append({
        "id": f"link-{cid}", "campaign_id": cid, "code": code,
        "state": "active", "mode": "direct",
    })


def _app(st, *, app_id: str, customer: int, campaign: str, created: str,
         paid: str | None = None, amount_rub: int = 1000) -> ApplicationDraft:
    stages = [{
        "description": "Этап", "amount_rub": amount_rub, "status": "accepted",
        "paid_at": paid,
    }] if paid else [{
        "description": "Этап", "amount_rub": amount_rub, "status": "awaiting_payment",
    }]
    app = ApplicationDraft(
        id=app_id, customer_telegram_id=customer, work_type_name="IT", topic=app_id,
        status="in_progress" if paid else "awaiting_payment", price_rub=amount_rub,
        created_at=created, first_paid_at=paid, payment_stages=stages,
    )
    app.manager_panel["source_snapshot"] = {
        "source_kind": "campaign", "campaign_id": campaign,
        "click_id": "click-a", "captured_at": created,
    }
    st.applications[app.id] = app
    return app


def _marketing_checks(st) -> None:
    _campaign(st, "c1", "campaign_a")
    st.owner_events.append({
        "event_id": "start-a", "event_name": "bot_started", "occurred_at": "2026-12-01T09:00:00+00:00",
        "origin": "bot", "visitor_id": visitor_key(2), "campaign_id": "c1",
        "is_test": False, "properties": {},
    })
    st.owner_ad_clicks.append({
        "id": "click-a", "campaign_id": "c1", "link_id": "link-c1",
        "occurred_at": "2026-12-01T08:59:00+00:00", "classification": "eligible",
        "matched_start_event_id": "start-a", "is_test": False,
    })
    st.owner_ad_stats.extend([
        {"id": "s1", "campaign_id": "c1", "metric": "impressions", "value": 2500,
         "actual_at": "2026-12-01T12:00:00+00:00", "state": "applied"},
        {"id": "s2", "campaign_id": "c1", "metric": "platform_clicks", "value": 100,
         "actual_at": "2026-12-01T12:00:00+00:00", "state": "applied"},
        {"id": "s3", "campaign_id": "c1", "metric": "spend", "value": 1000,
         "actual_at": "2026-12-01T12:00:00+00:00", "state": "applied"},
    ])
    _app(st, app_id="paid-a", customer=2, campaign="c1",
         created="2026-12-01T10:00:00+00:00", paid="2026-12-02T10:00:00+00:00", amount_rub=1000)
    _app(st, app_id="paid-b", customer=2, campaign="c1",
         created="2026-12-01T10:01:00+00:00", paid="2026-12-03T10:00:00+00:00", amount_rub=2000)
    data = owner_analytics.marketing_analytics(
        st, date_from="2026-12-01", date_to="2027-01-01", timezone_name="Europe/Moscow",
    )
    row = data["rows"][0]
    assert row["tracked_clicks"] == 1, row
    assert row["unique_starts"] == 1, row
    assert row["submitted_people"] == 1 and row["submitted"] == 2, row
    assert row["unique_payers"] == 1, row
    assert row["paid_orders"] == 2, row
    assert row["cohort_payers"] == 1 and row["cohort_paid_orders"] == 2, row
    assert row["cohort_conversion"] == 100.0, row
    assert "click_paid" not in row, row
    assert row["receipts_rub"] == 3000.0 and row["cohort_receipts_rub"] == 3000.0, row
    assert row["cac_rub"] == 1000.0, row
    metrics = {metric["metric_id"]: metric["value"] for metric in data["metrics"]}
    assert metrics["unique_payers"] == 1 and metrics["new_payers"] == 1, metrics
    assert metrics["cac"] == 1000.0, metrics
    funnel = {item["id"]: item["value"] for item in data["funnel"]}
    assert funnel["paid_people"] == 1 and funnel["paid_orders"] == 2, funnel

    # A campaign without any tracking source must return N/A, not zero.
    st.owner_campaigns.append({
        "id": "c-empty", "name": "c-empty", "code": "campaign_empty",
        "state": "active", "platform": "VK",
    })
    empty_data = owner_analytics.marketing_analytics(
        st, date_from="2026-12-01", date_to="2027-01-01", timezone_name="Europe/Moscow",
    )
    empty = next(row for row in empty_data["rows"] if row["id"] == "c-empty")
    assert empty["impressions"] is None and empty["tracked_clicks"] is None, empty
    assert empty["spend_rub"] is None and empty["cac_rub"] is None, empty
    assert empty["submitted"] is None, empty

    # Employee first launches are marked as test and do not inflate acquisition.
    st.roles[99] = "manager"
    internal = resolve_start(st, telegram_id=99, payload="campaign_a", update_id=501)
    assert internal["event"]["is_test"] is True, internal
    after_internal = owner_analytics.marketing_analytics(
        st, date_from="2026-12-01", date_to="2027-01-01", timezone_name="Europe/Moscow",
    )
    assert next(row for row in after_internal["rows"] if row["id"] == "c1")["unique_starts"] == 1


def _reset_marketing(st) -> None:
    st.owner_campaigns.clear()
    st.owner_campaign_links.clear()
    st.owner_ad_clicks.clear()
    st.owner_ad_stats.clear()
    st.owner_events.clear()
    st.applications.clear()


def _cohort_window_checks(st) -> None:
    _reset_marketing(st)
    st.owner_settings = {"observation_days": 10, "_version": 1}
    _campaign(st, "c-window", "campaign_window")
    st.owner_ad_clicks.append({
        "id": "click-window", "campaign_id": "c-window", "link_id": "link-c-window",
        "occurred_at": "2026-12-01T08:00:00+00:00", "classification": "eligible",
        "matched_start_event_id": "start-window-10", "is_test": False,
    })
    for customer, event_id in ((10, "start-window-10"), (11, "start-window-11")):
        st.owner_events.append({
            "event_id": event_id, "event_name": "bot_started",
            "occurred_at": "2026-12-01T09:00:00+00:00", "origin": "bot",
            "visitor_id": visitor_key(customer), "campaign_id": "c-window",
            "is_test": False, "properties": {},
        })
    st.owner_ad_stats.append({
        "id": "spend-window", "campaign_id": "c-window", "metric": "spend",
        "value": 300, "actual_at": "2026-12-01T12:00:00+00:00", "state": "applied",
    })
    _app(st, app_id="inside-window", customer=10, campaign="c-window",
         created="2026-12-01T10:00:00+00:00", paid="2026-12-05T10:00:00+00:00", amount_rub=1000)
    _app(st, app_id="outside-window", customer=11, campaign="c-window",
         created="2026-12-01T10:01:00+00:00", paid="2026-12-12T10:00:00+00:00", amount_rub=2000)
    prior = _app(st, app_id="prior-cohort", customer=12, campaign="c-window",
                 created="2026-11-01T10:00:00+00:00", paid="2026-12-06T10:00:00+00:00",
                 amount_rub=3000)
    prior.manager_panel["source_snapshot"]["captured_at"] = "2026-11-01T10:00:00+00:00"
    data = owner_analytics.marketing_analytics(
        st, date_from="2026-12-01", date_to="2027-01-01", timezone_name="Europe/Moscow",
    )
    row = data["rows"][0]
    # Actual period receipts include all three payments; cohort only the one
    # payment inside the 10-day observation window of a December cohort.
    assert row["receipts_rub"] == 6000.0, row
    assert row["paid_orders"] == 3, row
    assert row["unique_payers"] == 3, row
    assert row["cohort_receipts_rub"] == 1000.0, row
    assert row["cohort_paid_orders"] == 1 and row["cohort_payers"] == 1, row
    assert row["observation_days"] == 10, row
    assert row["cohort_conversion"] == 50.0, row
    assert data["quality"]["observation_days"] == 10
    assert data["actual"]["receipts_rub"] == 6000.0
    assert data["cohort"]["receipts_rub"] == 1000.0


def _product_checks(st) -> None:
    st.owner_events.clear()
    occurred = "2026-12-10T10:00:00+00:00"
    # Opening payment details is not starting an application attempt.
    record_product_event(
        st, telegram_id=20, event_name="payment_details_opened",
        attempt_id="payment-only", occurred_at=occurred, ui_version="customer_payment_v1",
        properties={"surface": "customer_payment"},
    )
    product = owner_analytics.product_analytics(
        st, date_from="2026-12-10", date_to="2026-12-11", timezone_name="Europe/Moscow",
    )
    funnel = {row["id"]: row["value"] for row in product["funnel"]}
    assert funnel["started"] == 0 and funnel["step"] == 0, funnel
    assert product["attempts"]["started"] == 0, product["attempts"]

    st.owner_events.clear()
    events = [
        ("application_started", occurred, "work_type", "v2"),
        ("form_step_viewed", "2026-12-10T10:00:05+00:00", "topic", "v2"),
        ("category_selected", "2026-12-10T10:00:02+00:00", "work_type", "v2"),
        ("form_step_completed", "2026-12-10T10:00:10+00:00", "topic", "v2"),
        ("form_step_completed", "2026-12-10T10:00:12+00:00", "topic", "v2"),
        ("form_step_completed", "2026-12-10T10:00:15+00:00", "discipline", "v2"),
        ("form_step_completed", "2026-12-10T10:00:20+00:00", "customer_deadline", "v2"),
        ("form_step_completed", "2026-12-10T10:00:25+00:00", "deadline_time", "v2"),
        ("form_step_completed", "2026-12-10T10:00:30+00:00", "complexity", "v2"),
        ("form_step_completed", "2026-12-10T10:00:35+00:00", "positions", "v2"),
        ("form_step_completed", "2026-12-10T10:00:40+00:00", "attachments", "v2"),
        ("form_step_back", "2026-12-10T10:00:45+00:00", "positions", "v2"),
    ]
    for name, at, step, version in events:
        record_product_event(
            st, telegram_id=20, event_name=name, attempt_id="attempt-v2",
            occurred_at=at, screen_id=step, ui_version=version,
            properties={
                "step_id": step,
                **({"category_id": "lab"} if name == "category_selected" else {}),
            },
        )
    record_domain_event(
        st, event_name="application_submitted", request_key="attempt-v2",
        occurred_at="2026-12-10T10:01:00+00:00", actor_role="customer",
        external_id="submit:attempt-v2",
    )
    product = owner_analytics.product_analytics(
        st, date_from="2026-12-10", date_to="2026-12-11", timezone_name="Europe/Moscow",
    )
    funnel = {row["id"]: row["value"] for row in product["funnel"]}
    assert funnel["started"] == 1, funnel
    assert funnel["work_type"] == 1 and funnel["topic"] == 1, funnel
    assert funnel["positions"] == 1 and funnel["attachments"] == 1, funnel
    assert funnel["step"] == 1 and funnel["submitted"] == 1, funnel
    assert product["attempts"]["retries"] == 1, product["attempts"]
    assert product["attempts"]["back_navigation"] == 1, product["attempts"]
    assert product["time"]["form_steps"][0]["samples"] == 1, product["time"]
    version_row = next(row for row in product["versions"] if row["version"] == "v2")
    assert version_row["submitted"] == 1, version_row
    assert product["quality"]["submitted_count"] == 1, product["quality"]


def _event_storage_checks(st, directory: Path) -> None:
    settings.crm_database_url = "sqlite:///" + str(directory / "analytics.sqlite")
    crm_db._engine = None
    crm_engine._Session = None
    st.owner_settings = {
        "telemetry_retention_days": 3650,
        "analytics_aggregate_retention_days": 3650,
        "_version": 1,
    }
    old = (datetime.now(timezone.utc) - timedelta(days=400)).isoformat()
    record_product_event(
        st, telegram_id=30, event_name="screen_opened", attempt_id="old",
        occurred_at=old, ui_version="v-old", properties={"step_id": "old"},
    )
    record_product_event(
        st, telegram_id=31, event_name="screen_opened", attempt_id="new",
        occurred_at=datetime.now(timezone.utc).isoformat(), ui_version="v-new",
        properties={"step_id": "new"}, external_id="evt-new",
    )
    with crm_db.session() as db:
        raw_before = db.scalar(crm_db.select(crm_db.func.count()).select_from(
            crm_db.OwnerAnalyticsEventRow
        ))
    assert raw_before == 2, raw_before
    # Idempotency must keep working after the in-memory cache is trimmed.
    st.owner_events.clear()
    duplicate = record_product_event(
        st, telegram_id=31, event_name="screen_opened", attempt_id="new",
        occurred_at=datetime.now(timezone.utc).isoformat(), ui_version="v-new",
        properties={"step_id": "new"}, external_id="evt-new",
    )
    assert duplicate["status"] == "duplicate", duplicate
    with crm_db.session() as db:
        assert db.scalar(crm_db.select(crm_db.func.count()).select_from(
            crm_db.OwnerAnalyticsEventRow
        )) == 2
    assert load_events_for_period(
        datetime.now(timezone.utc) - timedelta(days=450),
        datetime.now(timezone.utc) + timedelta(minutes=1),
    )
    st.owner_settings = {
        "telemetry_retention_days": 180,
        "analytics_aggregate_retention_days": 3650,
        "_version": 2,
    }
    result = apply_retention(st, force=True)
    assert result["deleted_raw_events"] == 0, result
    assert result["deletion_deferred"] == "historical_reports_require_event_facts"
    with crm_db.session() as db:
        raw_after = db.scalar(crm_db.select(crm_db.func.count()).select_from(
            crm_db.OwnerAnalyticsEventRow
        ))
        aggregates = db.scalar(crm_db.select(crm_db.func.count()).select_from(
            crm_db.OwnerAnalyticsDailyRow
        ))
    assert raw_after == 2, raw_after
    assert aggregates and aggregates >= 1, aggregates
    assert load_events_for_period(
        datetime.now(timezone.utc) - timedelta(days=450),
        datetime.now(timezone.utc) - timedelta(days=300),
    )


def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        settings.owner_analytics_secret = "owner-analytics-v2-secret"
        settings.crm_database_url = ""
        settings.crm_use_pg_store = False
        settings.crm_store_primary = False
        settings.crm_normalized_store = False
        storage.DATA_DIR = Path(directory)
        storage.DATA_FILE = Path(directory) / "store.json"
        st = storage.MemoryStore()
        storage.store = st
        st.roles.update({2: "customer", 10: "customer", 11: "customer", 12: "customer",
                         20: "customer", 30: "customer", 31: "customer"})
        _marketing_checks(st)
        _cohort_window_checks(st)
        _product_checks(st)
        _event_storage_checks(st, Path(directory))
    print("OK: marketing cohorts, N/A semantics, product funnel and PostgreSQL retention")


if __name__ == "__main__":
    main()
