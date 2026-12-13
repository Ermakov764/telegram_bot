"""Superuser V1.1 API: RBAC, campaigns, attribution, finance, reports and audit."""

from __future__ import annotations

import asyncio
import io
import json
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from openpyxl import load_workbook

from bot import storage
from bot.config import settings
from bot.staff_access import bootstrap_owner
from bot.staff_registry import upsert_staff_role
from bot.storage import ApplicationDraft, OrderDraft


async def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        settings.crm_database_url = "sqlite:///" + str(Path(directory) / "owner.sqlite")
        settings.crm_staff_from_db = True
        settings.webapp_dev_bypass = True
        settings.webapp_production = False
        settings.bot_username = "OwnerTestBot"
        settings.webapp_public_url = "https://owner.example"
        settings.owner_analytics_secret = "owner-test-secret"
        storage.DATA_DIR = Path(directory)
        storage.DATA_FILE = Path(directory) / "store.json"
        storage.store = storage.MemoryStore()
        storage.store.roles.update({500: "superuser", 501: "administrator", 777: "manager"})
        bootstrap_owner(500)
        upsert_staff_role(telegram_id=501, role="administrator")
        upsert_staff_role(telegram_id=777, role="manager")

        app = ApplicationDraft(
            id="req-demo", customer_telegram_id=9001, work_type_code="it",
            work_type_name="IT", topic="Оплаченный заказ", status="closed",
            price_rub=10000, first_paid_at="2026-12-02T10:00:00+00:00",
            created_at="2026-12-01T09:00:00+00:00",
            quoted_at="2026-12-01T12:00:00+00:00",
            payment_stages=[{
                "description": "Этап", "amount_rub": 10000, "status": "accepted",
                "paid_at": "2026-12-02T10:00:00+00:00", "executor_fee_kopecks": 400000,
            }],
        )
        app.manager_panel["owner_id"] = 777
        order = OrderDraft(
            id="ord-demo", application_id="req-demo", customer_telegram_id=9001,
            work_type_name="IT", topic="Оплаченный заказ", status="closed",
            manager_telegram_id=777, executor_telegram_id=800,
            executor_payout_kopecks=400000, created_at="2026-12-02T10:00:00+00:00",
        )
        storage.store.applications[app.id] = app
        storage.store.orders[order.id] = order

        from bot.owner_events import resolve_start
        import bot.webapp_api as webapp

        transport = httpx.ASGITransport(app=webapp.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            owner = {"X-Dev-Admin-Id": "500"}
            admin = {"X-Dev-Admin-Id": "501"}

            boot = await client.get("/api/superuser/bootstrap", headers=owner)
            assert boot.status_code == 200, boot.text
            assert boot.json()["owner"]["role"] == "superuser"
            assert (await client.get("/api/superuser/bootstrap", headers=admin)).status_code == 403
            assert (await client.get("/api/superuser/analytics/sales", headers=admin)).status_code == 403
            overview = await client.get(
                "/api/superuser/overview?from=2026-12-01&to=2027-01-01", headers=owner,
            )
            assert overview.status_code == 200, overview.text
            for section in ("sales", "marketing", "product", "team", "categories", "repeat", "seasonality"):
                response = await client.get(
                    f"/api/superuser/analytics/{section}?from=2026-12-01&to=2027-01-01",
                    headers=owner,
                )
                assert response.status_code == 200, (section, response.text)
            sales = (await client.get(
                "/api/superuser/analytics/sales?from=2026-12-01&to=2027-01-01", headers=owner,
            )).json()
            conversion = next(row for row in sales["metrics"] if row["metric_id"] == "conversion_submitted_paid")
            assert conversion["value"] == 100.0 and conversion["denominator"] == 1
            categories = (await client.get(
                "/api/superuser/analytics/categories?from=2026-12-01&to=2027-01-01", headers=owner,
            )).json()
            assert categories["rows"][0]["category"] == "IT"
            assert categories["rows"][0]["receipts_rub"] == 10000.0
            finance = (await client.get(
                "/api/superuser/finance/summary?from=2026-12-01&to=2027-01-01", headers=owner,
            )).json()
            finance_metrics = {row["metric_id"]: row["value"] for row in finance["metrics"]}
            assert finance_metrics["receipts"] == 10000.0
            assert finance_metrics["direct_accruals"] == 4000.0
            assert finance_metrics["contribution"] == 6000.0
            health = await client.get("/api/superuser/system/health", headers=owner)
            assert health.status_code == 200 and health.json()["items"]
            ufs_off = await client.get("/api/superuser/system/ufs/jobs", headers=owner)
            assert ufs_off.status_code == 503

            from bot.owner_model import now_iso

            event_time = now_iso()
            telemetry = await client.post(
                "/api/superuser/telemetry/events",
                headers={"X-Dev-Customer-Id": "9001"},
                json={"events": [
                    {"event_id": "ui-start", "event_name": "application_started",
                     "occurred_at": event_time, "attempt_id": "owner-test-attempt",
                     "session_id": "owner-test-session", "screen_id": "new_application",
                     "ui_version": "bot_v1", "properties": {"surface": "telegram_bot"}},
                    {"event_id": "ui-category", "event_name": "category_selected",
                     "occurred_at": event_time, "attempt_id": "owner-test-attempt",
                     "session_id": "owner-test-session", "screen_id": "work_type",
                     "ui_version": "bot_v1", "properties": {"category_id": "it"}},
                    {"event_id": "ui-step", "event_name": "form_step_completed",
                     "occurred_at": event_time, "attempt_id": "owner-test-attempt",
                     "session_id": "owner-test-session", "screen_id": "topic",
                     "ui_version": "bot_v1", "properties": {"step_id": "topic"}},
                ]},
            )
            assert telemetry.status_code == 200, telemetry.text
            assert len(telemetry.json()["accepted"]) == 3, telemetry.json()
            assert telemetry.json()["rejected"] == [] and telemetry.json()["duplicate"] == []
            product = await client.get("/api/superuser/analytics/product", headers=owner)
            assert product.status_code == 200, product.text
            product_data = product.json()
            funnel = {row["id"]: row["value"] for row in product_data["funnel"]}
            assert funnel["started"] >= 1 and funnel["work_type"] >= 1 and funnel["topic"] >= 1
            # A single completed field must not count as all required steps.
            assert funnel["step"] == 0, funnel
            assert product_data["quality"]["event_count"] >= 3

            forbidden_setting = await client.patch(
                "/api/superuser/settings/observation_days", headers=admin,
                json={"key": "observation_days", "value": 10, "expected_version": 0, "reason": "x"},
            )
            assert forbidden_setting.status_code == 403

            page = await client.get("/owner")
            assert page.status_code == 200 and "Кабинет владельца" in page.text
            assert (await client.get("/owner-static/owner.js")).status_code == 200

            created = await client.post(
                "/api/superuser/campaigns", headers=owner,
                json={"name": "VK launch", "platform": "VK", "state": "active",
                      "starts_on": "2026-12-01", "ends_on": "", "budget_rub": 50000},
            )
            assert created.status_code == 200, created.text
            campaign = created.json()["campaign"]
            campaign_id = campaign["id"]
            app.manager_panel["source_snapshot"] = {
                "source_kind": "campaign", "campaign_id": campaign_id,
                "captured_at": "2026-12-01T09:00:00+00:00",
            }
            stale = await client.patch(
                f"/api/superuser/campaigns/{campaign_id}", headers=owner,
                json={"expected_version": 99, "name": "stale"},
            )
            assert stale.status_code == 409
            disposable = await client.post(
                "/api/superuser/campaigns", headers=owner,
                json={"name": "Disposable", "platform": "Другое", "state": "active"},
            )
            disposable_id = disposable.json()["campaign"]["id"]
            archived = await client.patch(
                f"/api/superuser/campaigns/{disposable_id}", headers=owner,
                json={"expected_version": 1, "state": "archived"},
            )
            assert archived.status_code == 200
            reactivate = await client.patch(
                f"/api/superuser/campaigns/{disposable_id}", headers=owner,
                json={"expected_version": 2, "state": "active"},
            )
            assert reactivate.status_code == 409

            link_response = await client.post(
                f"/api/superuser/campaigns/{campaign_id}/links", headers=owner,
                json={"label": "story", "mode": "redirect"},
            )
            assert link_response.status_code == 200, link_response.text
            link = link_response.json()["link"]
            redirect = await client.get(f"/r/{link['code']}", headers={"User-Agent": "Mozilla/5.0"})
            assert redirect.status_code == 303
            location = redirect.headers["location"]
            assert location.startswith("https://t.me/OwnerTestBot?start=")
            token = location.split("start=", 1)[1]
            started = resolve_start(storage.store, telegram_id=9001, payload=token, update_id=1)
            assert started["context"]["campaign_id"] == campaign_id
            assert started["context"]["click_id"]
            repeated = resolve_start(storage.store, telegram_id=9001, payload=token, update_id=1)
            assert repeated["event"]["event_id"] == started["event"]["event_id"]
            assert sum(1 for row in storage.store.owner_ad_clicks
                       if row.get("matched_start_event_id")) == 1

            imported = await client.post(
                f"/api/superuser/campaigns/{campaign_id}/imports", headers=owner,
                json={"apply": True, "source": "cabinet", "rows": [
                    {"date": "2026-12-01", "metric": "impressions", "value": 50000, "external_key": "month"},
                    {"date": "2026-12-01", "metric": "platform_clicks", "value": 1500, "external_key": "month"},
                    {"date": "2026-12-01", "metric": "spend", "value": 2500, "external_key": "month"},
                ]},
            )
            assert imported.status_code == 200, imported.text
            again = await client.post(
                f"/api/superuser/campaigns/{campaign_id}/imports", headers=owner,
                json={"apply": True, "source": "cabinet", "rows": [
                    {"date": "2026-12-01", "metric": "spend", "value": 2500, "external_key": "month"},
                ]},
            )
            assert again.status_code == 200 and again.json()["rows"][0]["existing"] is True
            assert sum(1 for row in storage.store.owner_ad_stats if row.get("metric") == "spend") == 1

            marketing = await client.get(
                "/api/superuser/analytics/marketing?from=2026-12-01&to=2026-12-31", headers=owner,
            )
            assert marketing.status_code == 200, marketing.text
            row = marketing.json()["rows"][0]
            assert row["spend_rub"] == 2500.0 and row["impressions"] == 50000
            assert row["ctr"] == 3.0 and row["tracked_clicks"] == 1 and row["matched_clicks"] == 1
            assert row["unique_starts"] == 1 and row["submitted_people"] == 1
            assert row["submitted"] == 1 and row["unique_payers"] == 1 and row["paid_orders"] == 1
            assert row["receipts_rub"] == 10000.0 and row["cohort_payers"] == 1
            assert row["cac_rub"] == 2500.0
            assert "click_paid" not in row

            accrual = await client.post(
                "/api/superuser/finance/manager-accruals", headers=owner,
                json={"manager_id": 777, "amount_rub": 14000, "period_start": "2026-12-01",
                      "period_end": "2026-12-31", "reason": "Ручное начисление", "basis_key": "probe-1"},
            )
            assert accrual.status_code == 200, accrual.text
            accrual_id = accrual.json()["accrual"]["id"]
            idempotent = await client.post(
                "/api/superuser/finance/manager-accruals", headers=owner,
                json={"manager_id": 777, "amount_rub": 14000, "period_start": "2026-12-01",
                      "period_end": "2026-12-31", "reason": "Повтор", "basis_key": "probe-1"},
            )
            assert idempotent.status_code == 200 and idempotent.json()["idempotent"] is True

            payout = await client.post(
                "/api/superuser/finance/manager-payouts", headers=owner,
                json={"manager_id": 777, "actual_at": "2026-12-10",
                      "external_ref": "bank-1", "allocations": [
                          {"accrual_id": accrual_id, "amount_rub": 5000},
                      ]},
            )
            assert payout.status_code == 200, payout.text
            duplicate_payment = await client.post(
                "/api/superuser/finance/manager-payouts", headers=owner,
                json={"manager_id": 777, "actual_at": "2026-12-11",
                      "external_ref": "bank-1", "allocations": [
                          {"accrual_id": accrual_id, "amount_rub": 1000},
                      ]},
            )
            assert duplicate_payment.status_code == 409
            overpay = await client.post(
                "/api/superuser/finance/manager-payouts", headers=owner,
                json={"manager_id": 777, "actual_at": "2026-12-11",
                      "external_ref": "bank-2", "allocations": [
                          {"accrual_id": accrual_id, "amount_rub": 99999},
                      ]},
            )
            assert overpay.status_code == 422
            obligations = await client.get("/api/superuser/finance/obligations", headers=owner)
            assert obligations.status_code == 200
            manager_row = next(
                item for item in obligations.json()["rows"]
                if item["type"] == "manager_payable" and item["manager_id"] == 777
            )
            assert manager_row["outstanding_kopecks"] == 900000

            correction = await client.post(
                f"/api/superuser/finance/manager-accruals/{accrual_id}/correct",
                headers=owner, json={"amount_rub": 1000, "reason": "Корректировка"},
            )
            assert correction.status_code == 200, correction.text
            corrected = await client.get("/api/superuser/finance/obligations", headers=owner)
            corrected_row = next(
                item for item in corrected.json()["rows"]
                if item["type"] == "manager_payable" and item["manager_id"] == 777
            )
            assert corrected_row["outstanding_kopecks"] == 800000

            expense = await client.post(
                "/api/superuser/finance/other-expenses", headers=owner,
                json={"title": "Хостинг", "category": "Инфраструктура", "amount_rub": 800,
                      "actual_at": "2026-12-05", "state": "paid"},
            )
            assert expense.status_code == 200, expense.text

            telemetry = await client.post(
                "/api/superuser/telemetry/events", headers={"X-Dev-Customer-Id": "9001"},
                json={"events": [
                    {"event_id": "evt-1", "event_name": "application_started",
                     "attempt_id": "attempt-1", "session_id": "s-1",
                     "occurred_at": "2026-12-01T10:00:00+00:00"},
                    {"event_id": "evt-2", "event_name": "category_selected",
                     "attempt_id": "attempt-1", "session_id": "s-1",
                     "properties": {"category_id": "cat-it"}},
                ]},
            )
            assert telemetry.status_code == 200, telemetry.text
            duplicate = await client.post(
                "/api/superuser/telemetry/events", headers={"X-Dev-Customer-Id": "9001"},
                json={"events": [{"event_id": "evt-1", "event_name": "application_started"}]},
            )
            assert duplicate.json()["duplicate"]
            forged = await client.post(
                "/api/superuser/telemetry/events", headers={"X-Dev-Customer-Id": "9001"},
                json={"events": [{"event_id": "evt-3", "event_name": "payment_confirmed"}]},
            )
            assert forged.json()["rejected"]

            reports = []
            for fmt, magic in (("xlsx", b"PK"), ("csv", b"PK"), ("json", b"{"), ("pdf", b"%PDF")):
                response = await client.post(
                    "/api/superuser/reports", headers={**owner, "Idempotency-Key": f"report-{fmt}"},
                    json={"name": f"Отчёт {fmt}", "date_from": "2026-12-01", "date_to": "2027-01-01",
                          "format": fmt, "sections": ["summary", "finance", "marketing", "methodology"]},
                )
                assert response.status_code == 202, response.text
                report = response.json()["report"]
                assert report["state"] == "ready", report
                download = await client.get(
                    f"/api/superuser/reports/{report['id']}/download", headers=owner,
                )
                assert download.status_code == 200 and download.content.startswith(magic)
                reports.append((report, download.content))
            xlsx = load_workbook(io.BytesIO(reports[0][1]))
            assert {"Параметры", "Сводка", "Методика"}.issubset(set(xlsx.sheetnames))
            assert reports[0][0]["params"]["from"] == "2026-12-01"
            assert reports[0][0]["params"]["to"] == "2027-01-01"
            csv_zip = zipfile.ZipFile(io.BytesIO(reports[1][1]))
            manifest = csv_zip.read("manifest.json").decode()
            assert "files" in manifest
            assert "README.txt" in csv_zip.namelist()
            assert "utf-8-sig" in csv_zip.read("README.txt").decode()
            json_report = json.loads(reports[2][1])
            assert json_report["schema_version"] == "1.0" and "sections" in json_report
            assert b"9001" not in reports[2][1]
            from bot.owner_reports import _write_csv

            csv_path = Path(directory) / "injection.zip"
            _write_csv(csv_path, {"summary": {
                "columns": ["Показатель"], "rows": [{"Показатель": "=1+1"}],
            }}, {"from": "2026-12-01", "to": "2027-01-01", "timezone": "Europe/Moscow"})
            with zipfile.ZipFile(csv_path) as archive:
                csv_text = archive.read("summary.csv").decode("utf-8-sig")
            assert "'=1+1" in csv_text
            same_report = await client.post(
                "/api/superuser/reports", headers={**owner, "Idempotency-Key": "report-json"},
                json={"name": "Отчёт json", "date_from": "2026-12-01", "date_to": "2027-01-01",
                      "format": "json", "sections": ["summary", "finance", "marketing", "methodology"]},
            )
            assert same_report.status_code == 202
            assert same_report.json()["report"]["id"] == reports[2][0]["id"]
            conflict_report = await client.post(
                "/api/superuser/reports", headers={**owner, "Idempotency-Key": "report-json"},
                json={"name": "Другой", "date_from": "2026-12-01", "date_to": "2027-01-01",
                      "format": "xlsx", "sections": ["summary"]},
            )
            assert conflict_report.status_code == 409
            retried = await client.post(
                f"/api/superuser/reports/{reports[2][0]['id']}/retry", headers=owner,
            )
            assert retried.status_code == 202 and retried.json()["report"]["id"] != reports[2][0]["id"]

            settings_response = await client.get("/api/superuser/settings", headers=owner)
            assert settings_response.status_code == 200
            version = settings_response.json()["version"]
            patched = await client.patch(
                "/api/superuser/settings/observation_days", headers=owner,
                json={"key": "observation_days", "value": 45,
                      "expected_version": version, "reason": "Проверка"},
            )
            assert patched.status_code == 200
            stale_settings = await client.patch(
                "/api/superuser/settings/observation_days", headers=owner,
                json={"key": "observation_days", "value": 60,
                      "expected_version": version, "reason": "Повтор"},
            )
            assert stale_settings.status_code == 409

            backup = await client.post("/api/superuser/system/backups", headers=owner)
            assert backup.status_code == 202
            verified = await client.post(
                f"/api/superuser/system/backups/{backup.json()['backup']['id']}/verify",
                headers=owner,
            )
            assert verified.status_code == 200 and verified.json()["backup"]["verify_state"] == "passed"

            audit = await client.get("/api/superuser/audit?kind=owner", headers=owner)
            assert audit.status_code == 200 and audit.json()["appendOnly"] is True
            assert any(event["action"] == "settings.update" for event in audit.json()["events"])

            message = await client.post(
                "/api/superuser/messages", headers=owner,
                json={"text": "Проверьте очередь", "to": "administrator"},
            )
            assert message.status_code == 200
            inbox = await client.get("/api/superuser/messages", headers=owner)
            assert any(row["sender"] == "owner" for row in inbox.json()["messages"])
            admin_thread = await client.get("/api/admin/owner-thread", headers=admin)
            assert admin_thread.status_code == 200
            assert any(row["sender"] == "owner" for row in admin_thread.json()["messages"])
            reply = await client.post(
                "/api/admin/owner-thread", headers=admin,
                json={"text": "Принято в работу", "row": ""},
            )
            assert reply.status_code == 200
            inbox = await client.get("/api/superuser/messages", headers=owner)
            assert any(row["text"] == "Принято в работу" for row in inbox.json()["messages"])
            assert (await client.get("/api/superuser/messages", headers=admin)).status_code == 403

    print("PASS: superuser RBAC, campaigns, attribution, finance, reports, settings, backup and audit")


if __name__ == "__main__":
    asyncio.run(main())
