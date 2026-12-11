#!/usr/bin/env python3
"""Проверка трёх последовательных платежей и сдач без Telegram."""
import sys
import tempfile
import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot.storage as storage
import bot.webapp_api as api
from bot.config import settings
from bot.webapp_auth import WebAppUser
from bot.customer_acceptance import process_acceptances
from fastapi import HTTPException


def main():
    with tempfile.TemporaryDirectory() as tmp:
        storage.DATA_DIR = Path(tmp)
        storage.DATA_FILE = Path(tmp) / "store.json"
        settings.executor_telegram_ids = "3"
        st = storage.MemoryStore()
        st.roles.update({2: "manager", 3: "executor"})
        api.store = st
        app = st.create_application(1)
        app.status = "awaiting_price"
        app.work_type_code = "thesis_higher"
        st._create_work_task("quote", "application", app.id)
        assert st.claim_application(app.id, 2)[0]
        stages = [{"description": f"Глава {i}", "amount_rub": i * 1000} for i in range(1, 4)]
        assert st.set_quoted(app.id, 6000, payment_requisites="СБП", payment_stages=stages)
        receipt = {"file_id": "receipt", "kind": "photo"}
        for index in range(3):
            assert app.amount_due() == stages[index]["amount_rub"]
            assert st.report_payment(app.id, receipt=receipt)
            if index == 1:
                old_version = app.payment_receipt_version
                assert st.reject_payment(app.id, manager_id=2)[0]
                assert st.report_payment(app.id, receipt=receipt)
                assert app.payment_receipt_version != old_version
                try:
                    asyncio.run(api.post_payment_confirm(
                        app.id,
                        api.ConfirmPaymentIn(receipt_version=old_version, actual_amount=app.amount_due(), bank_confirmed=True),
                        WebAppUser(2, None),
                    ))
                    raise AssertionError("Устаревший чек был подтверждён")
                except HTTPException as error:
                    assert error.status_code == 409
            assert st.confirm_payment(app.id)[0]
            order = st.order_for_application(app.id)
            if index == 0:
                offer = next(o for o in st.executor_offers if o["order_id"] == order.id)
                assert st.accept_executor_offer(offer["id"], executor_id=3)[0]
            assert order.executor_telegram_id == 3 and order.status == "in_progress"
            row, error = st.submit_executor_work(order.id, 3, [{"file_id": f"work{index}"}], "")
            assert not error and row["stage"] == index
            assert st.review_executor_work(order.id, 2, "accept", "")[0]
            row["customer_delivered_indices"] = [0]
            assert st.advance_order(order.id, action="deliver_accepted")[0]
            class Bot:
                async def send_message(self, *args, **kwargs):
                    return None
            order.review_notice_pending = False
            order.review_deadline_at = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
            asyncio.run(process_acceptances(Bot(), st))
            assert order.status == "delivered"
            if index < 2:
                assert st.terminalize_order(order.id, status="closed")[0] is None
            assert st.accept_order_stage(order.id)[0]
            if index < 2:
                assert order.status == "awaiting_stage_payment" and app.status == "awaiting_payment"
                assert st.submit_executor_work(order.id, 3, [{"file_id": "early"}], "")[0] is None
                assert not st.executor_payouts
            st = storage.MemoryStore()
            st.roles.update({2: "manager", 3: "executor"})
            api.store = st
            app = st.applications[app.id]
        assert st.orders[order.id].status == "payout_pending"
        assert len(st.executor_payouts) == 1
        assert [stage["status"] for stage in app.payment_stages] == ["accepted"] * 3
    print("OK: three payments, retained executor, stage gating and final payout")


if __name__ == "__main__":
    main()
