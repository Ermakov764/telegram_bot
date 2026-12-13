#!/usr/bin/env python3
"""Regression checks for API v1 auth, receipts, payment stages and payouts."""

from __future__ import annotations

import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import HTTPException
from fastapi.testclient import TestClient

import bot.contract_api as contract_api
import bot.storage as storage
import bot.webapp_api as webapp_api
from bot.config import settings
from bot.payout_ledger import new_statement
from bot.webapp_api import app
from bot.webapp_auth import WebAppUser


def expect(response, status: int, label: str) -> dict:
    assert response.status_code == status, f"{label}: {response.status_code} {response.text}"
    return response.json()


def main() -> None:
    settings.webapp_dev_bypass = True
    settings.manager_telegram_ids = "2,4"
    settings.executor_telegram_ids = "3"
    settings.admin_telegram_ids = "5"
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as patches:
        storage.DATA_DIR = Path(tmp)
        storage.DATA_FILE = Path(tmp) / "store.json"
        patches.enter_context(patch("bot.file_service_client.ufs_enabled", return_value=False))
        patches.enter_context(
            patch(
                "bot.payment_receipt_upload.store_receipt_in_telegram",
                new=AsyncMock(return_value=("telegram-receipt-file", "file")),
            )
        )

        async def with_bot(operation):
            return await operation(object())

        patches.enter_context(patch("bot.bot_client.with_bot", with_bot))
        st = storage.MemoryStore()
        st.roles = {
            1: "customer",
            2: "manager",
            3: "executor",
            4: "manager",
            5: "administrator",
        }
        storage.store = st
        webapp_api.store = st
        contract_api.store = st
        client = TestClient(app)
        customer = {"X-Dev-Customer-Id": "1"}
        owner_manager = {"X-Dev-Manager-Id": "2"}
        foreign_manager = {"X-Dev-Manager-Id": "4"}
        administrator = {"X-Dev-Admin-Id": "5"}

        # 1. Idempotency cache must be partitioned by credentials.
        def parse_signed_init_data(raw: str | None):
            return WebAppUser(1, None) if raw == "signed-user-1" else None

        with (
            patch("bot.webapp_auth.parse_init_data", side_effect=parse_signed_init_data),
            patch.object(settings, "webapp_dev_bypass", False),
            patch.object(settings, "webapp_production", True),
        ):
            body = {
                "work_type_code": "coursework",
                "work_type_name": "Курсовая",
                "topic": "Идемпотентность",
                "description": "ТЗ",
            }
            auth_headers = {
                "Authorization": "tma signed-user-1",
                "Idempotency-Key": "idem-auth-vs-anonymous",
            }
            first = client.post("/api/v1/applications", headers=auth_headers, json=body)
            expect(first, 201, "idempotency first authenticated")
            replay = client.post("/api/v1/applications", headers=auth_headers, json=body)
            expect(replay, 201, "idempotency replay")
            assert replay.headers.get("x-idempotent-replay") == "1"
            assert replay.json()["data"]["application_id"] == first.json()["data"]["application_id"]
            anonymous = client.post(
                "/api/v1/applications",
                headers={"Idempotency-Key": "idem-auth-vs-anonymous"},
                json=body,
            )
            expect(anonymous, 401, "anonymous same key")
            assert "x-idempotent-replay" not in anonymous.headers

        created = client.post(
            "/api/v1/applications",
            headers=customer,
            json={
                "work_type_code": "coursework",
                "work_type_name": "Курсовая",
                "topic": "Защита API",
                "description": "ТЗ",
                "discipline": "Экономика",
            },
        )
        app_id = expect(created, 201, "application created")["data"]["application_id"]
        quoted = client.post(
            f"/api/v1/applications/{app_id}/quote",
            headers=owner_manager,
            json={
                "price_rub": 6000,
                "service_fee_rub": 1800,
                "executor_payout_rub": 4200,
                "payment_requisites": "СБП",
                "schedule_mode": "fifty_fifty",
                "require_acceptance": True,
            },
        )
        expect(quoted, 200, "quote")
        expect(
            client.post(
                f"/api/v1/applications/{app_id}/quote/accept",
                headers=customer,
                json={"accepted": True},
            ),
            409,
            "quote acceptance disabled",
        )
        # Existing applications may still await requisites after migration.
        st.applications[app_id].status = "awaiting_requisites"
        send_requisites_headers = {
            **owner_manager,
            # Present from the start so the same credential identity can be
            # replayed after the manager loses the role.
            "X-Dev-Customer-Id": "2",
            "Idempotency-Key": "idem-manager-role-revoked",
        }
        expect(
            client.post(
                f"/api/v1/payments/{app_id}:П1/send-requisites",
                headers=send_requisites_headers,
            ),
            200,
            "requisites sent",
        )

        # 3. report-paid must not invent a receipt.
        no_receipt = client.post(f"/api/v1/payments/{app_id}:П1/report-paid", headers=customer)
        expect(no_receipt, 422, "report-paid without body")
        fake_receipt = client.post(
            f"/api/v1/payments/{app_id}:П1/report-paid",
            headers=customer,
            json={"receipt_file_id": "api:П1:invented"},
        )
        expect(fake_receipt, 422, "report-paid with unknown receipt")
        application = st.applications[app_id]
        assert application.payment_receipt is None
        assert not st.has_open_payment_verify(app_id)

        receipt_init = client.post(
            f"/api/v1/payments/{app_id}:П1/receipts",
            headers=customer,
            json={"filename": "receipt.pdf", "content_type": "application/pdf", "size_bytes": 64},
        )
        receipt_id = expect(receipt_init, 201, "receipt upload init")["data"]["receipt_file_id"]
        with patch(
            "bot.contract_api.store_uploaded_receipt",
            new=AsyncMock(side_effect=HTTPException(503, "temporary storage failure")),
        ):
            failed_upload = client.put(
                f"/api/v1/payments/{app_id}:П1/receipts/{receipt_id}",
                headers=customer,
                files={"file": ("receipt.pdf", b"%PDF-1.4 receipt", "application/pdf")},
            )
        expect(failed_upload, 503, "receipt upload temporary failure")
        application = st.applications[app_id]
        assert receipt_id in application.payment_receipt_uploads
        assert not application.payment_receipt_uploads[receipt_id].get("receipt")

        retry_upload = client.put(
            f"/api/v1/payments/{app_id}:П1/receipts/{receipt_id}",
            headers=customer,
            files={"file": ("receipt.pdf", b"%PDF-1.4 receipt", "application/pdf")},
        )
        expect(retry_upload, 200, "receipt upload retry")
        assert application.payment_receipt_uploads[receipt_id]["receipt"]["file_id"] == "telegram-receipt-file"

        # A fresh store simulates a process restart: the upload registry must
        # survive because it is persisted on the application, not in a module dict.
        st = storage.MemoryStore()
        storage.store = st
        webapp_api.store = st
        contract_api.store = st
        application = st.applications[app_id]
        assert receipt_id in application.payment_receipt_uploads
        assert application.payment_receipt_uploads[receipt_id]["receipt"]["file_id"] == "telegram-receipt-file"

        expect(
            client.post(
                f"/api/v1/payments/{app_id}:П1/report-paid",
                headers=customer,
                json={"receipt_file_id": receipt_id, "comment": "СБП"},
            ),
            200,
            "report-paid after restart",
        )
        application = st.applications[app_id]
        assert application.payment_receipt["file_id"] == "telegram-receipt-file"
        assert not application.payment_receipt["file_id"].startswith("api:")
        assert receipt_id not in application.payment_receipt_uploads

        # 5. URL payment stage must select the confirmed stage.
        premature_stage = client.post(
            f"/api/v1/payments/{app_id}:П2/confirm",
            headers=owner_manager,
            json={"confirmed_amount": 300000, "manager_comment": "Не тот этап"},
        )
        expect(premature_stage, 409, "P2 before P1")
        assert application.payment_schedule[0]["payment_status"] == "customer_reported_paid"
        assert application.payment_schedule[1]["payment_status"] == "created"

        # 2. A foreign manager cannot confirm someone else's payment.
        foreign_confirm = client.post(
            f"/api/v1/payments/{app_id}:П1/confirm",
            headers=foreign_manager,
            json={"confirmed_amount": 300000, "manager_comment": "Чужой платёж"},
        )
        expect(foreign_confirm, 403, "foreign manager payment confirm")
        assert application.status == "awaiting_payment"
        assert application.payment_schedule[0]["payment_status"] == "customer_reported_paid"

        confirmed = client.post(
            f"/api/v1/payments/{app_id}:П1/confirm",
            headers=owner_manager,
            json={"confirmed_amount": 300000, "manager_comment": "Поступление найдено"},
        )
        confirmed_data = expect(confirmed, 200, "owner confirms P1")["data"]
        assert confirmed_data["payment_code"] == "П1"
        assert confirmed_data["order_id"]
        order_id = confirmed_data["order_id"]
        application = st.applications[app_id]
        assert application.payment_schedule[0]["payment_status"] == "confirmed"
        assert application.payment_schedule[1]["payment_status"] == "created"
        order = st.orders[order_id]
        assert order.status == "awaiting_executor"

        # 4. Payouts are impossible before accepted work and without receipt/requisites.
        order.executor_telegram_id = 3
        payout_body = {
            "executor_id": 3,
            "order_id": order_id,
            "amount": int(order.executor_payout_kopecks or 420000),
            "currency": "RUB",
            "reason": "Досрочная выплата",
        }
        expect(
            client.post("/api/v1/payouts", headers=foreign_manager, json=payout_body),
            403,
            "foreign manager payout create",
        )
        expect(
            client.post("/api/v1/payouts", headers=owner_manager, json=payout_body),
            409,
            "payout before accepted work",
        )
        premature_payout = {
            "id": "premature-payout",
            "order_id": order_id,
            "executor_id": 3,
            "amount_kopecks": int(order.executor_payout_kopecks or 420000),
            "status": "pending",
            "statement": new_statement(int(order.executor_payout_kopecks or 420000)),
            "created_at": storage.utc_now_iso(),
        }
        st.executor_payouts.append(premature_payout)
        expect(
            client.post(
                "/api/v1/payouts/premature-payout/confirm",
                headers=owner_manager,
                json={"payment_reference": "BANK-EARLY", "comment": "До работы"},
            ),
            409,
            "payout confirm before accepted work",
        )
        assert premature_payout["status"] == "pending"

        order.executor_telegram_id = 3
        order.status = "payout_pending"
        expect(
            client.post(
                "/api/v1/payouts/premature-payout/confirm",
                headers=foreign_manager,
                json={"payment_reference": "BANK-FOREIGN", "comment": "Чужая выплата"},
            ),
            403,
            "foreign manager payout confirm",
        )
        expect(
            client.post(
                "/api/v1/payouts/premature-payout/receipts",
                headers=owner_manager,
                files={"file": ("payout.pdf", b"%PDF-1.4 payout", "application/pdf")},
            ),
            409,
            "payout receipt before requisites",
        )
        premature_payout.update(status="requisites_confirmed", requisites="СБП +79990000000")
        expect(
            client.post(
                "/api/v1/payouts/premature-payout/confirm",
                headers=owner_manager,
                json={"payment_reference": "BANK-NO-RECEIPT", "comment": "Без чека"},
            ),
            409,
            "payout confirm without receipt",
        )
        expect(
            client.post(
                "/api/v1/payouts/premature-payout/receipts",
                headers=owner_manager,
                files={"file": ("payout.pdf", b"%PDF-1.4 payout", "application/pdf")},
            ),
            201,
            "payout receipt upload",
        )
        paid = client.post(
            "/api/v1/payouts/premature-payout/confirm",
            headers=owner_manager,
            json={"payment_reference": "BANK-OK", "comment": "Переведено"},
        )
        paid_data = expect(paid, 200, "payout confirmed")["data"]
        assert paid_data["status"] == "paid"
        assert paid_data["payment_reference"] == "BANK-OK"
        assert premature_payout["status"] == "paid"
        assert st.orders[order_id].status == "closed"

        # 4. Administration may operate on any application/order, preserving
        # the real actor in audit instead of impersonating its manager.
        admin_app_resp = client.post(
            "/api/v1/applications",
            headers=customer,
            json={
                "work_type_code": "coursework",
                "work_type_name": "Курсовая",
                "topic": "Административная операция",
                "description": "ТЗ",
            },
        )
        admin_app_id = expect(admin_app_resp, 201, "admin test application")["data"]["application_id"]
        expect(
            client.post(
                f"/api/v1/applications/{admin_app_id}/quote",
                headers=owner_manager,
                json={
                    "price_rub": 6000,
                    "service_fee_rub": 1800,
                    "executor_payout_rub": 4200,
                    "payment_requisites": "СБП",
                    "schedule_mode": "fifty_fifty",
                    "require_acceptance": True,
                },
            ),
            200,
            "admin test quote",
        )
        expect(
            client.post(
                f"/api/v1/applications/{admin_app_id}/quote/accept",
                headers=customer,
                json={"accepted": True},
            ),
            409,
            "admin test quote acceptance disabled",
        )
        st.applications[admin_app_id].status = "awaiting_requisites"
        expect(
            client.post(
                f"/api/v1/payments/{admin_app_id}:П1/send-requisites",
                headers=administrator,
            ),
            200,
            "administrator sends requisites",
        )
        status_rows = [
            row for row in st.status_history
            if row.get("entity_id") == admin_app_id and row.get("reason") == "Реквизиты отправлены"
        ]
        assert status_rows and status_rows[-1]["actor_id"] == "5"
        assert status_rows[-1]["actor_role"] == "administrator"
        assert status_rows[-1]["source"] == "api"

        admin_receipt_init = client.post(
            f"/api/v1/payments/{admin_app_id}:П1/receipts",
            headers=customer,
            json={"filename": "admin-receipt.pdf", "content_type": "application/pdf", "size_bytes": 64},
        )
        admin_receipt_id = expect(admin_receipt_init, 201, "admin test receipt init")["data"]["receipt_file_id"]
        expect(
            client.put(
                f"/api/v1/payments/{admin_app_id}:П1/receipts/{admin_receipt_id}",
                headers=customer,
                files={"file": ("admin-receipt.pdf", b"%PDF-1.4 admin", "application/pdf")},
            ),
            200,
            "admin test receipt upload",
        )
        expect(
            client.post(
                f"/api/v1/payments/{admin_app_id}:П1/report-paid",
                headers=customer,
                json={"receipt_file_id": admin_receipt_id},
            ),
            200,
            "admin test report-paid",
        )
        admin_confirm = client.post(
            f"/api/v1/payments/{admin_app_id}:П1/confirm",
            headers=administrator,
            json={"confirmed_amount": 300000, "manager_comment": "Проверено администратором"},
        )
        expect(admin_confirm, 200, "administrator confirms payment")
        admin_audit = [
            row for row in st.audit_log
            if row.get("action") == "payment.confirmed"
            and row.get("actor_id") == "5"
        ]
        assert admin_audit
        assert admin_audit[-1]["actor_role"] == "administrator"
        assert admin_audit[-1]["source"] == "api"
        admin_order = st.order_for_application(admin_app_id)
        assert admin_order and admin_order.manager_telegram_id == 2
        assert admin_order.manager_telegram_id != 5
        order_created_audit = [
            row for row in st.audit_log
            if row.get("action") == "order.created"
            and row.get("entity_id") == admin_order.id
        ]
        assert order_created_audit
        assert order_created_audit[-1]["actor_id"] == "5"
        assert order_created_audit[-1]["actor_role"] == "administrator"
        assert order_created_audit[-1]["source"] == "api"
        expect(
            client.get(f"/api/v1/orders/{order_id}/payout", headers=administrator),
            200,
            "administrator reads order payout",
        )

        # Administration may complete a payout of another manager's order.
        payout_app = storage.ApplicationDraft(
            id="admin-payout-app", customer_telegram_id=1, status="in_progress"
        )
        payout_order = storage.OrderDraft(
            id="admin-payout-order",
            application_id=payout_app.id,
            customer_telegram_id=1,
            manager_telegram_id=2,
            executor_telegram_id=3,
            executor_payout_kopecks=42000,
            status="payout_pending",
        )
        st.applications[payout_app.id] = payout_app
        st.orders[payout_order.id] = payout_order
        admin_payout = {
            "id": "admin-payout",
            "order_id": payout_order.id,
            "executor_id": 3,
            "amount_kopecks": 42000,
            "status": "requisites_confirmed",
            "requisites": "СБП +79990000000",
            "requisites_version": "v1",
            "receipt": {"kind": "document", "file_id": "payout-receipt-file", "name": "payout.pdf"},
            "statement": new_statement(42000),
            "created_at": storage.utc_now_iso(),
        }
        st.executor_payouts.append(admin_payout)
        admin_payout_confirm = client.post(
            "/api/v1/payouts/admin-payout/confirm",
            headers=administrator,
            json={"payment_reference": "ADMIN-BANK-OK", "comment": "Проверено администратором"},
        )
        expect(admin_payout_confirm, 200, "administrator confirms foreign payout")
        assert admin_payout["status"] == "paid"
        assert admin_payout["paid_by"] == 5
        assert payout_order.status == "closed"
        assert payout_order.manager_telegram_id == 2

        # Replaying an idempotent response must revalidate resource ownership.
        st.applications[app_id].manager_panel["owner_id"] = 4
        reassigned_replay = client.post(
            f"/api/v1/payments/{app_id}:П1/send-requisites",
            headers=send_requisites_headers,
        )
        expect(reassigned_replay, 403, "reassigned manager cached replay")
        assert "x-idempotent-replay" not in reassigned_replay.headers
        st.applications[app_id].manager_panel["owner_id"] = 2

        # Replaying an idempotent response must revalidate the actor's role.
        st.roles[2] = "customer"
        revoked_headers = {**owner_manager, "X-Dev-Customer-Id": "2"}
        expect(
            client.post(
                f"/api/v1/payments/{app_id}:П1/send-requisites",
                headers=revoked_headers,
            ),
            403,
            "revoked manager direct request",
        )
        revoked_replay = client.post(
            f"/api/v1/payments/{app_id}:П1/send-requisites",
            headers=send_requisites_headers,
        )
        expect(revoked_replay, 403, "revoked manager cached replay")
        assert "x-idempotent-replay" not in revoked_replay.headers
        st.roles[2] = "manager"

        spec = client.get("/api/v1/openapi.json")
        assert spec.status_code == 200
        for path in (
            "/api/v1/payments/{payment_id}/receipts",
            "/api/v1/payments/{payment_id}/receipts/{receipt_id}",
            "/api/v1/payouts/{payout_id}/receipts",
        ):
            assert path in spec.text, path
    print("OK: API v1 security and finance guards")


if __name__ == "__main__":
    main()
