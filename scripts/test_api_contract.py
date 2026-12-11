#!/usr/bin/env python3
"""Smoke test for the Doc 11 ``/api/v1`` contract."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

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
    with tempfile.TemporaryDirectory() as tmp:
        storage.DATA_DIR = Path(tmp)
        storage.DATA_FILE = Path(tmp) / "store.json"
        st = storage.MemoryStore()
        st.roles = {1: "customer", 2: "manager", 3: "executor"}
        storage.store = st
        webapp_api.store = st
        contract_api.store = st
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
        assert accepted.status_code == 200, accepted.text

        sent = client.post(f"/api/v1/payments/{app_id}:П1/send-requisites", headers=manager)
        assert sent.status_code == 200, sent.text
        reported = client.post(f"/api/v1/payments/{app_id}:П1/report-paid", headers=customer)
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

        st.orders[order_id].executor_telegram_id = 3
        st.orders[order_id].executor_payout_kopecks = 420000
        payout = client.post(
            "/api/v1/payouts",
            headers=manager,
            json={"executor_id": 3, "order_id": order_id, "amount": 420000, "currency": "RUB", "reason": "Закрытие"},
        )
        assert payout.status_code == 201, payout.text
        payout_id = payout.json()["data"]["id"]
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
