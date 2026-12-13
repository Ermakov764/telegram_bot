#!/usr/bin/env python3
"""Regression checks for owner telemetry, attribution and report data integrity."""

from __future__ import annotations

import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bot.storage as storage
from bot import owner_analytics, owner_reports
from bot.config import settings
from bot.owner_events import record_domain_event, record_product_event, resolve_start
from bot.storage import ApplicationDraft


def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        settings.owner_analytics_secret = "owner-integrity-secret"
        settings.bot_username = "OwnerIntegrityBot"
        settings.webapp_public_url = "https://owner.example"
        settings.crm_database_url = ""
        settings.crm_use_pg_store = False
        settings.crm_store_primary = False
        settings.crm_normalized_store = False
        storage.DATA_DIR = Path(directory)
        storage.DATA_FILE = Path(directory) / "store.json"
        st = storage.MemoryStore()
        storage.store = st
        st.roles.update({1: "customer", 2: "customer"})
        st.owner_campaigns.extend([
            {"id": "campaign-a", "code": "campaign_a", "state": "active", "name": "A"},
            {"id": "campaign-b", "code": "campaign_b", "state": "active", "name": "B"},
        ])
        st.owner_campaign_links.extend([
            {"id": "link-a", "campaign_id": "campaign-a", "code": "campaign_a",
             "state": "active", "mode": "direct"},
            {"id": "link-b", "campaign_id": "campaign-b", "code": "campaign_b",
             "state": "active", "mode": "direct"},
        ])

        # message_id is unique per chat in Telegram. Two customers with the same
        # message_id must both keep their own first-touch campaign context.
        first = resolve_start(st, telegram_id=1, payload="campaign_a", update_id=1)
        second = resolve_start(st, telegram_id=2, payload="campaign_b", update_id=1)
        assert first["context"]["campaign_id"] == "campaign-a"
        assert second["context"]["campaign_id"] == "campaign-b"
        repeated = resolve_start(st, telegram_id=1, payload="campaign_a", update_id=1)
        assert repeated["event"]["event_id"] == first["event"]["event_id"]
        assert len([row for row in st.owner_events if row.get("event_name") == "bot_started"]) == 2

        occurred = "2026-12-10T10:00:00+00:00"
        for event_name, step in (
            ("application_started", "new_application"),
            ("category_selected", "work_type"),
            ("form_step_completed", "topic"),
            ("action_started", "save_draft"),
            ("action_succeeded", "save_draft"),
        ):
            record_product_event(
                st, telegram_id=1, event_name=event_name, attempt_id="attempt-a",
                session_id="session-a", screen_id=step,
                action_id="save_draft" if event_name.startswith("action_") else None,
                occurred_at=occurred, ui_version="bot_v1",
                properties={"platform": "android", "step_id": step},
            )
        record_domain_event(
            st, event_name="application_submitted", request_key="attempt-a",
            occurred_at=occurred, actor_role="customer", external_id="submit:attempt-a",
        )
        # Domain payment fact must not become a fake product attempt.
        record_domain_event(
            st, event_name="payment_confirmed", request_key="attempt-a",
            occurred_at=occurred, actor_role="manager", external_id="payment:attempt-a:0",
        )
        product = owner_analytics.product_analytics(
            st, date_from="2026-12-10", date_to="2026-12-11", timezone_name="Europe/Moscow",
        )
        funnel = {row["id"]: row["value"] for row in product["funnel"]}
        assert funnel["started"] == 1, funnel
        assert funnel["work_type"] == 1, funnel
        assert funnel["topic"] == 1, funnel
        # One completed field is not the full required step set.
        assert funnel["step"] == 0, funnel
        assert funnel["submitted"] == 1 and funnel["cancelled"] == 0, funnel
        required_step = next(row for row in product["form_steps"] if row["id"] == "topic")
        assert required_step["required"] is True, required_step
        optional_step = next(row for row in product["form_steps"] if row["id"] == "description")
        assert optional_step["optional"] is True, optional_step
        assert product["quality"]["event_count"] == 5, product["quality"]
        assert product["quality"]["submitted_count"] == 1, product["quality"]
        assert next(row for row in product["versions"] if row["version"] == "bot_v1")["submitted"] == 1
        assert product["buttons"][0]["started"] == 1 and product["buttons"][0]["success"] == 1
        assert product["devices"] == [{
            "platform": "android", "events": 5, "visitors": 1, "sessions": 1,
        }]


        unpaid_stage = ApplicationDraft(
            id="unpaid-stage", customer_telegram_id=2, status="in_progress",
            price_rub=1000,
            payment_stages=[{"description": "1", "amount_rub": 1000, "status": "awaiting_payment"}],
        )
        assert owner_analytics._paid_kopecks(unpaid_stage) == 0

        staged = ApplicationDraft(
            id="staged-app", customer_telegram_id=1, work_type_name="IT",
            status="awaiting_payment", price_rub=3000,
            created_at="2026-12-01T10:00:00+00:00",
            payment_stages=[
                {"description": "1", "amount_rub": 1000, "status": "awaiting_payment",
                 "customer_deadline": (datetime.now(timezone.utc) - timedelta(hours=1)).astimezone(ZoneInfo("Europe/Moscow")).isoformat()},
                {"description": "2", "amount_rub": 1000, "status": "pending"},
                {"description": "3", "amount_rub": 1000, "status": "pending"},
            ],
        )
        st.applications[staged.id] = staged
        obligations = owner_analytics.finance_obligations(st)
        staged_rows = [row for row in obligations["rows"] if row["type"] == "customer_receivable"]
        assert len(staged_rows) == 3, staged_rows
        assert obligations["totals"]["incoming_kopecks"] == 300000
        assert obligations["totals"]["conditional"] == 2
        assert obligations["totals"]["overdue"] == 1, obligations["totals"]

        staged.payment_stages[0]["paid_at"] = "2026-12-02T10:00:00+00:00"
        staged.payment_stages[0]["status"] = "accepted"
        obligations = owner_analytics.finance_obligations(st)
        staged_rows = [row for row in obligations["rows"] if row["type"] == "customer_receivable"]
        assert len(staged_rows) == 2
        assert obligations["totals"]["incoming_kopecks"] == 200000
        assert all(row["condition"] == "conditional" for row in staged_rows)

        staged_multi = ApplicationDraft(
            id="staged-multi", customer_telegram_id=1, work_type_name="IT",
            status="in_progress", price_rub=2000,
            created_at="2026-12-01T10:00:00+00:00",
            payment_stages=[
                {"description": "1", "amount_rub": 1000, "status": "in_progress",
                 "paid_at": "2026-12-02T10:00:00+00:00", "executor_fee_kopecks": 300},
                {"description": "2", "amount_rub": 1000, "status": "in_progress",
                 "paid_at": "2027-01-05T10:00:00+00:00", "executor_fee_kopecks": 300},
            ],
        )
        st.applications[staged_multi.id] = staged_multi
        december = owner_analytics.finance_summary(
            st, date_from="2026-12-01", date_to="2027-01-01", timezone_name="Europe/Moscow",
        )
        january = owner_analytics.finance_summary(
            st, date_from="2027-01-01", date_to="2027-02-01", timezone_name="Europe/Moscow",
        )
        assert {row["metric_id"]: row["value"] for row in december["metrics"]}["direct_accruals"] == 3.0
        assert {row["metric_id"]: row["value"] for row in january["metrics"]}["direct_accruals"] == 3.0

        # 23:30 UTC on Dec 1 is already Dec 2 in Europe/Moscow.
        local = ApplicationDraft(
            id="local-day", customer_telegram_id=2, work_type_name="IT",
            status="awaiting_price", price_rub=1000,
            created_at="2026-12-01T23:30:00+00:00",
        )
        st.applications[local.id] = local
        sales = owner_analytics.sales_analytics(
            st, date_from="2026-12-01", date_to="2026-12-03", timezone_name="Europe/Moscow",
        )
        assert sales["daily"] == [
            {"date": "2026-12-01", "submitted": 2, "paid": 2},
            {"date": "2026-12-02", "submitted": 1, "paid": 0},
        ], sales["daily"]
        seasonality = owner_analytics.seasonality_analytics(
            st, date_from="2026-12-01", date_to="2026-12-03", timezone_name="Europe/Moscow",
        )
        by_day = {row["date"]: row for row in seasonality["rows"]}
        assert by_day["2026-12-02"]["applications"] == 1, by_day
        assert "2026-12-01" in by_day

        sections = owner_reports.collect_sections(st, {
            "from": "2026-12-01", "to": "2026-12-11", "timezone": "Europe/Moscow",
            "sections": ["product"],
        })
        tabs = [row["Вкладка"] for row in sections["product"]["rows"]]
        assert tabs == [
            "Воронка", "Кнопки", "Пути", "Ошибки", "Время",
            "Устройства", "Отзывы", "Версии",
        ], tabs

    print("OK: attribution dedupe, product telemetry, staged obligations, timezone days and product report")


if __name__ == "__main__":
    main()
