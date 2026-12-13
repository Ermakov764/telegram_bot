#!/usr/bin/env python3
"""Regression checks for the ten documented gap areas."""

from __future__ import annotations

import asyncio
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import bot.storage as storage
from bot.audit import verify_audit_chain
from bot.config import settings
from bot.executor_offers import create_offers_for_order
from bot.payout_ledger import add_component, new_statement, to_payload
from bot.payment_schedule import due_remaining
from bot.pricing import registry, update_parameters
from bot.sla import run_sla_tick


def make_app(st, price=6000, work_type="coursework"):
    app = st.create_application(1)
    app.work_type_code = work_type
    app.work_type_name = "Курсовая"
    app.topic = "Тема"
    app.discipline = "Экономика"
    app.customer_deadline_at = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    app.status = "awaiting_price"
    st._create_work_task("quote", "application", app.id)
    st.claim_application(app.id, 2)
    return app


def pay(st, app, amount=None, manager=2):
    receipt = {"file_id": f"r-{app.payment_receipt_version}-{len(app.payment_reject_history)}", "kind": "photo"}
    assert st.report_payment(app.id, receipt=receipt)
    updated, error = st.confirm_payment(app.id, actual_amount=amount, manager_id=manager)
    assert updated and not error
    return updated


def candidate(st, eid, rating, discipline="Экономика"):
    st.roles[eid] = "executor"
    st.admin_executor_meta[str(eid)] = {
        "competence": 5,
        "rating": rating,
        "work_limit": 12,
        "disciplines": [discipline],
    }


def run() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        storage.DATA_DIR = Path(tmp)
        storage.DATA_FILE = Path(tmp) / "store.json"
        st = storage.MemoryStore()
        st.roles[2] = "manager"
        settings.manager_telegram_ids = "2"
        settings.developer_telegram_ids = ""
        settings.executor_telegram_ids = "31,32"
        candidate(st, 31, 4.8)
        candidate(st, 32, 4.0)

        # 50/50 schedule, human identifiers and partial payment.
        app = make_app(st)
        assert st.set_quoted(app.id, 6000, payment_requisites="СБП", schedule_mode="fifty_fifty")
        assert [stage["amount_rub"] for stage in app.payment_schedule] == [3000, 3000]
        assert app.customer_number.startswith("К") and len(app.customer_number) == 7
        assert app.payment_schedule[0]["payment_code"] == "П1"
        assert app.payment_schedule[1]["before_delivery"] is True
        pay(st, app, 1000)
        assert app.status == "awaiting_payment"
        assert app.amount_due() == 2000
        assert not st.order_for_application(app.id)
        pay(st, app, 2000)
        order = st.order_for_application(app.id)
        assert order and order.status in {"awaiting_executor", "in_progress"}
        assert order.number.startswith("КР-") and order.number.endswith("-001")

        # Sequential matching: only the best candidate is pending.
        create_offers_for_order(st, order.id)
        offers = [row for row in st.executor_offers if row["order_id"] == order.id]
        pending = [row for row in offers if row["status"] == "pending"]
        queued = [row for row in offers if row["status"] == "queued"]
        assert len(pending) == 1 and pending[0]["executor_telegram_id"] == 31
        assert len(queued) == 1 and queued[0]["executor_telegram_id"] == 32
        assert st.reject_executor_offer(pending[0]["id"], executor_id=31)[0]
        next_pending = next(row for row in st.executor_offers if row["status"] == "pending")
        assert next_pending["executor_telegram_id"] == 32
        assert st.accept_executor_offer(next_pending["id"], executor_id=32)[0]

        # Work review requires the final payment for a 50/50 order.
        submission, error = st.submit_executor_work(order.id, 32, [{"file_id": "work"}], "Готово")
        assert submission and not error
        assert st.review_executor_work(order.id, 2, "accept", "")[0]
        assert order.status == "awaiting_final_payment"
        assert st.advance_order(order.id, action="deliver_accepted")[0] is None
        pay(st, app, 3000)
        assert order.status == "quality_accepted"
        submission["customer_delivered_indices"] = [0]
        assert st.advance_order(order.id, action="deliver_accepted")[0]
        assert order.status == "delivered"


        # Overpayment is credited to the next payment.
        over = make_app(st, price=6000)
        assert st.set_quoted(over.id, 6000, payment_requisites="СБП", schedule_mode="fifty_fifty")
        pay(st, over, 3500)
        assert over.payment_schedule[0]["payment_status"] == "overpaid"
        assert over.payment_schedule[1]["credited_rub"] == 500
        assert due_remaining(over.payment_schedule[1]) == 2500
        assert over.payment_schedule[0]["overpayment_rub"] == 500

        # Legacy acceptance parameter still proceeds directly to payment.
        quote = make_app(st, price=3000)
        assert st.set_quoted(quote.id, 3000, payment_requisites="СБП", require_acceptance=True)
        assert quote.status == "awaiting_payment"
        assert not quote.quote_acceptance_required
        assert st.accept_quote(quote.id, 1)[0] is None
        assert st.send_requisites(quote.id, 2)[0] is None
        assert quote.payment_requisites == "СБП"
        assert quote.status == "awaiting_payment"

        # Audit/status history and payout statement.
        ok, detail = verify_audit_chain(st)
        assert ok, detail
        assert any(row["entity_id"] == app.id for row in st.status_history)
        assert any(row["action"] == "payment.confirmed" for row in st.audit_log)
        statement = new_statement(300000)
        add_component(statement, "checks", 69000)
        add_component(statement, "penalties", 20000)
        add_component(statement, "bonuses", 10000)
        assert to_payload(statement)["total_kopecks"] == 221000

        # SLA escalation and parameter registry.
        settings.admin_telegram_ids = "9"
        settings.superuser_telegram_id = "10"
        old = storage.ApplicationDraft(
            id="oldquote",
            customer_telegram_id=5,
            work_type_name="Лаба",
            status="awaiting_price",
            created_at=(datetime.now(timezone.utc) - timedelta(minutes=31)).isoformat(),
        )
        st.applications[old.id] = old

        class Bot:
            def __init__(self):
                self.sent = []

            async def send_message(self, uid, text, **kwargs):
                self.sent.append((uid, text))

        bot = Bot()
        events = asyncio.run(run_sla_tick(bot, st))
        assert any(event["level"] == 3 for event in events)
        second = asyncio.run(run_sla_tick(bot, st))
        assert not second, "SLA events must not duplicate"
        snapshot = update_parameters(st, {"payment.first_min_percent": 60}, actor_id=9, reason="test")
        assert snapshot["after"]["payment.first_min_percent"] == 60
        registry_rows = {row["key"]: row for row in registry(st)["parameters"]}
        assert registry_rows["matching.rating_weight"]["value"] == 40
        assert registry_rows["sla.superuser_minutes"]["value"] == 15

        # Matching timeouts and weights come from the admin parameter registry.
        from bot.matching import response_timeout_minutes, score_weights

        update_parameters(
            st,
            {"matching.day_timeout_minutes": 7, "matching.night_timeout_minutes": 77},
            actor_id=9,
            reason="test",
        )
        day_now = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
        night_now = datetime(2026, 1, 1, 0, tzinfo=timezone.utc)
        assert response_timeout_minutes(day_now, store=st) == 7
        assert response_timeout_minutes(night_now, store=st) == 77
        weights = score_weights(st)
        assert abs(sum(weights.values()) - 1.0) < 0.0001

        # Stage activation uses the configured payment terms.
        from bot.payment_schedule import activate_stage, build_schedule

        late = storage.ApplicationDraft(
            id="activestage",
            customer_telegram_id=6,
            work_type_code="coursework",
            work_type_name="Курсовая",
            price_rub=6000,
        )
        late.payment_schedule = build_schedule(late, mode="fifty_fifty", store=st)
        update_parameters(st, {"payment.next_due_days": 4}, actor_id=9, reason="test")
        activated = activate_stage(late, 1, store=st)
        assert activated is not None
        delta = datetime.fromisoformat(activated["due_at"]) - datetime.now(timezone.utc)
        assert 3.9 * 86400 < delta.total_seconds() < 4.1 * 86400

        # Audit logs for privileged views and file access.
        from bot.audit import record_file_access, record_login_view

        record_login_view(st, actor_id=9, actor_role="administrator", target_user_id=31, reason="test")
        record_file_access(
            st, actor_id=9, actor_role="administrator", file_id="f-1",
            application_id=app.id, action="download", source="admin_panel",
        )
        assert st.login_view_log and st.file_access_logs
        ok, detail = verify_audit_chain(st)
        assert ok, detail

        # Silent offers are misses; three in a row trigger a temporary pause.
        from bot.matching import record_offer_miss, release_expired_pauses

        for _ in range(3):
            record_offer_miss(st, 31, now=datetime.now(timezone.utc))
        assert 31 in st.executor_paused
        assert st.admin_executor_meta["31"].get("paused_until")
        assert st.admin_executor_meta["31"]["offer_stats"]["misses"] >= 3
        released = release_expired_pauses(
            st, now=datetime.now(timezone.utc) + timedelta(days=30)
        )
        assert 31 in released and 31 not in st.executor_paused
        ok, detail = verify_audit_chain(st)
        assert ok, detail

        st.save()
        reloaded = storage.MemoryStore()
        assert reloaded.applications[app.id].customer_number == app.customer_number
        assert reloaded.orders[order.id].number == order.number
        assert reloaded.audit_log

    print(
        "OK: payment schedules, partial/overpay, matching, final payment, "
        "IDs, direct payment, audit, payout, SLA, settings"
    )


if __name__ == "__main__":
    run()

