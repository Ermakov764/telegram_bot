#!/usr/bin/env python3
"""Smoke test for the Doc 11 ``/api/v1`` contract."""

from __future__ import annotations

import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

import bot.contract_api as contract_api
import bot.storage as storage
import bot.webapp_api as webapp_api
from bot.config import settings
from bot.webapp_api import app


def main() -> None:
    settings.webapp_dev_bypass = True
    settings.manager_telegram_ids = "2"
    settings.executor_telegram_ids = "3"
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as patches:
        storage.DATA_DIR = Path(tmp)
        storage.DATA_FILE = Path(tmp) / "store.json"
        patches.enter_context(patch("bot.file_service_client.ufs_enabled", return_value=False))
        patches.enter_context(
            patch(
                "bot.payment_receipt_upload.store_receipt_in_telegram",
                new=AsyncMock(return_value=("telegram-receipt", "file")),
            )
        )

        async def with_bot(operation):
            return await operation(object())

        patches.enter_context(patch("bot.bot_client.with_bot", with_bot))
        st = storage.MemoryStore()
        st.roles = {1: "customer", 2: "manager", 3: "executor"}
        storage.store = st
        webapp_api.store = st
        contract_api.store = st
        from bot import customer_payment_view

        patches.enter_context(patch.object(customer_payment_view, "store", st))
        client = TestClient(app)
        customer = {"X-Dev-Customer-Id": "1"}
        manager = {"X-Dev-Manager-Id": "2"}

        created = client.post(
            "/api/v1/applications",
            headers=customer,
            json={
                "work_type_code": "coursework",
                "work_type_name": "Курсовая",
                "topic": "Тема",
                "description": "ТЗ",
                "discipline": "Экономика",
            },
        )
        assert created.status_code == 201, created.text
        app_id = created.json()["data"]["application_id"]

        quoted = client.post(
            f"/api/v1/applications/{app_id}/quote",
            headers=manager,
            json={
                "price_rub": 6000,
                "service_fee_rub": 1800,
                "executor_payout_rub": 4200,
                "payment_requisites": "СБП",
                "schedule_mode": "fifty_fifty",
                "require_acceptance": True,
            },
        )
        assert quoted.status_code == 200, quoted.text
        assert len(quoted.json()["data"]["payment_schedule"]) == 2

        accepted = client.post(
            f"/api/v1/applications/{app_id}/quote/accept",
            headers=customer,
            json={"accepted": True},
        )
        assert accepted.status_code == 409, accepted.text
        assert st.applications[app_id].status == "awaiting_payment"
        assert not st.applications[app_id].quote_acceptance_required

        sent = client.post(f"/api/v1/payments/{app_id}:П1/send-requisites", headers=manager)
        assert sent.status_code == 409, sent.text
        assert st.applications[app_id].payment_requisites == "СБП"
        receipt_init = client.post(
            f"/api/v1/payments/{app_id}:П1/receipts",
            headers=customer,
            json={"filename": "receipt.pdf", "content_type": "application/pdf", "size_bytes": 64},
        )
        assert receipt_init.status_code == 201, receipt_init.text
        receipt_id = receipt_init.json()["data"]["receipt_file_id"]
        receipt_upload = client.put(
            f"/api/v1/payments/{app_id}:П1/receipts/{receipt_id}",
            headers=customer,
            files={"file": ("receipt.pdf", b"%PDF-1.4 receipt", "application/pdf")},
        )
        assert receipt_upload.status_code == 200, receipt_upload.text
        reported = client.post(
            f"/api/v1/payments/{app_id}:П1/report-paid",
            headers=customer,
            json={"receipt_file_id": receipt_id, "comment": "Оплата по СБП"},
        )
        assert reported.status_code == 200, reported.text
        confirmed = client.post(
            f"/api/v1/payments/{app_id}:П1/confirm",
            headers=manager,
            json={"confirmed_amount": 300000, "manager_comment": "Поступление найдено"},
        )
        assert confirmed.status_code == 200, confirmed.text
        assert confirmed.json()["data"]["order_id"]
        order_number = client.get(f"/api/v1/applications/{app_id}", headers=manager).json()["data"]["order_number"]
        assert order_number.startswith("КР-")

        # Idempotency-Key replays the first response instead of creating a duplicate.
        idem_headers = {**customer, "Idempotency-Key": "create-app-once"}
        first = client.post(
            "/api/v1/applications",
            headers=idem_headers,
            json={"work_type_code": "lab", "work_type_name": "Лаба", "topic": "Т2", "description": "ТЗ"},
        )
        second = client.post(
            "/api/v1/applications",
            headers=idem_headers,
            json={"work_type_code": "lab", "work_type_name": "Лаба", "topic": "Т2", "description": "ТЗ"},
        )
        assert first.status_code == 201 and second.status_code == 201
        assert first.json()["data"]["application_id"] == second.json()["data"]["application_id"]
        assert second.headers.get("x-idempotent-replay") == "1"

        # Error envelope and validation errors follow Doc 11.
        missing = client.get("/api/v1/orders/does-not-exist", headers=manager)
        assert missing.status_code == 404 and missing.json()["success"] is False
        assert missing.json()["error"]["code"] == "NOT_FOUND"
        invalid = client.post("/api/v1/applications", headers=customer, json={"work_type_code": "x" * 70})
        assert invalid.status_code == 422 and invalid.json()["error"]["code"] == "VALIDATION_ERROR"

        # Two-step application file upload.
        second_app = first.json()["data"]["application_id"]
        upload = client.post(
            f"/api/v1/applications/{second_app}/files",
            headers=customer,
            json={"filename": "materials.docx", "content_type": "application/msword", "size_bytes": 1024},
        )
        assert upload.status_code == 201, upload.text
        assert upload.json()["data"]["upload_url"].endswith(upload.json()["data"]["file_id"])

        # Revisions, payout registry and delivery guard.
        order_id = client.get(f"/api/v1/applications/{app_id}", headers=manager).json()["data"]["order_id"]
        revision = client.post(
            f"/api/v1/orders/{order_id}/revisions",
            headers=manager,
            json={"revision_type": "paid_edit", "description": "Добавить раздел", "deadline": "2030-01-01T12:00:00+00:00"},
        )
        assert revision.status_code == 201, revision.text
        assert revision.json()["data"]["revision"]["revision_type"] == "paid_edit"

        order = st.orders[order_id]
        order.executor_telegram_id = 3
        order.executor_payout_kopecks = 420000
        order.customer_accepted_at = storage.utc_now_iso()
        order.status = "delivered"
        final_stage = st.applications[app_id].payment_schedule[1]
        final_stage.update(
            confirmed_amount_rub=final_stage["amount_rub"],
            payment_status="confirmed",
            status="in_progress",
            paid_at=storage.utc_now_iso(),
        )
        finalized, finalize_error = st.terminalize_order(order_id, status="closed")
        assert finalized and finalized.status == "payout_pending", finalize_error
        payout_row = st.payout_for_order(order_id)
        assert payout_row
        payout_row.update(status="requisites_confirmed", requisites="СБП +79990000000")
        payout = client.post(
            "/api/v1/payouts",
            headers=manager,
            json={"executor_id": 3, "order_id": order_id, "amount": 420000, "currency": "RUB", "reason": "Закрытие"},
        )
        assert payout.status_code == 201, payout.text
        payout_id = payout.json()["data"]["id"]
        payout_receipt = client.post(
            f"/api/v1/payouts/{payout_id}/receipts",
            headers=manager,
            files={"file": ("payout.pdf", b"%PDF-1.4 payout", "application/pdf")},
        )
        assert payout_receipt.status_code == 201, payout_receipt.text
        confirmed_payout = client.post(
            f"/api/v1/payouts/{payout_id}/confirm",
            headers=manager,
            json={"payment_reference": "BANK-1", "comment": "Переведено"},
        )
        assert confirmed_payout.status_code == 200, confirmed_payout.text
        assert confirmed_payout.json()["data"]["status"] == "paid"
        payout_rows = client.get("/api/v1/payouts?executor_id=3", headers=manager)
        assert payout_rows.status_code == 200 and payout_rows.json()["data"]["payouts"]

        delivered = client.post(f"/api/v1/orders/{order_id}/deliver", headers=manager)
        assert delivered.status_code == 409
        assert delivered.json()["error"]["code"] == "CONFLICT"

        spec = client.get("/api/v1/openapi.json")
        assert spec.status_code == 200
        for path in (
            "/api/v1/payments/{payment_id}/confirm",
            "/api/v1/applications/{application_id}/files",
            "/api/v1/orders/{order_id}/revisions",
            "/api/v1/orders/{order_id}/deliver",
            "/api/v1/payouts",
            "/api/v1/payouts/{payout_id}/confirm",
        ):
            assert path in spec.text, path
    print("OK: API v1 contract")


if __name__ == "__main__":
    main()
