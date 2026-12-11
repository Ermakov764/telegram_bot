#!/usr/bin/env python3
"""Handoff, notices and settings completion test for admin/manager V1.1."""

import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import httpx

from bot import storage
from bot.config import settings


def make_owned_app(st, customer_id: int, manager_id: int, topic: str):
    app = st.create_application(customer_id)
    app.status = "awaiting_price"
    app.topic = topic
    st._create_work_task("quote", "application", app.id, priority=10)
    ok, error = st.claim_application(app.id, manager_id)
    assert ok, error
    return app


async def main():
    with tempfile.TemporaryDirectory() as directory:
        storage.DATA_DIR = Path(directory)
        storage.DATA_FILE = Path(directory) / "store.json"
        settings.webapp_dev_bypass = True
        settings.webapp_production = False
        settings.manager_telegram_ids = "2,6"
        settings.admin_telegram_ids = "4"
        storage.store = storage.MemoryStore()
        st = storage.store
        st.roles.update({2: "manager", 4: "administrator", 6: "manager"})
        app = make_owned_app(st, 1, 2, "Передаваемая заявка")
        second = make_owned_app(st, 3, 2, "Вторая заявка")
        free = st.create_application(5)
        free.status = "awaiting_price"
        free.topic = "Свободная заявка"

        import bot.webapp_api as api

        transport = httpx.ASGITransport(app=api.app)
        mgr2 = {"X-Dev-Manager-Id": "2"}
        mgr6 = {"X-Dev-Manager-Id": "6"}
        admin = {"X-Dev-Admin-Id": "4"}
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            preview = await client.post(
                "/api/manager/handoffs/preview",
                headers=mgr2,
                json={"object_ids": [app.id, second.id]},
            )
            assert preview.status_code == 200, preview.text
            assert preview.json()["counts"]["objects"] == 2

            created = await client.post(
                "/api/manager/handoffs",
                headers=mgr2,
                json={
                    "to_manager_id": 6,
                    "object_ids": [app.id, second.id],
                    "reason": "Передача смены",
                },
            )
            assert created.status_code == 200, created.text
            handoff = created.json()
            assert handoff["state"] == "pending"
            assert st.application_claimed_by(app.id) == 2

            workspace = await client.get("/api/manager/workspace", headers=mgr6)
            assert workspace.status_code == 200, workspace.text
            assert any(item["type"] == "handoff" for item in workspace.json()["notices"])
            assert len(workspace.json()["handoffs"]) == 1

            accepted_by_sender = await client.post(
                f"/api/manager/handoffs/{handoff['id']}/accept",
                headers=mgr2,
                json={"expected_version": handoff["version"]},
            )
            assert accepted_by_sender.status_code == 403

            accepted = await client.post(
                f"/api/manager/handoffs/{handoff['id']}/accept",
                headers=mgr6,
                json={"expected_version": handoff["version"]},
            )
            assert accepted.status_code == 200, accepted.text
            assert accepted.json()["state"] == "accepted"
            assert st.application_claimed_by(app.id) == 6
            assert st.application_claimed_by(second.id) == 6
            assert all(
                task.claimed_by == 6
                for task in st.work_tasks.values()
                if task.entity_id in {app.id, second.id}
            )

            repeat = await client.post(
                f"/api/manager/handoffs/{handoff['id']}/accept",
                headers=mgr6,
                json={"expected_version": handoff["version"]},
            )
            assert repeat.status_code == 200
            assert repeat.json()["state"] == "accepted"

            admin_list = await client.get("/api/admin/handoffs", headers=admin)
            assert admin_list.status_code == 200
            assert len(admin_list.json()["handoffs"]) == 1
            manager_card = await client.get("/api/admin/managers/6/workspace", headers=admin)
            assert manager_card.status_code == 200, manager_card.text
            card = manager_card.json()
            assert card["stats"]["apps"] >= 1
            assert card["applications"]
            assert "score" in card and "handoffs" in card

            admin_preview = await client.post(
                "/api/admin/handoffs/preview",
                headers=admin,
                json={"from_manager_id": 6, "object_ids": [app.id]},
            )
            assert admin_preview.status_code == 200, admin_preview.text
            admin_created = await client.post(
                "/api/admin/handoffs",
                headers=admin,
                json={
                    "from_manager_id": 6,
                    "to_manager_id": 2,
                    "object_ids": [app.id],
                    "reason": "Ручная передача администратором",
                },
            )
            assert admin_created.status_code == 200, admin_created.text
            admin_handoff = admin_created.json()
            assert st.application_claimed_by(app.id) == 6
            cancelled = await client.post(
                f"/api/admin/handoffs/{admin_handoff['id']}/cancel",
                headers=admin,
                json={"reason": "Передумали"},
            )
            assert cancelled.status_code == 200, cancelled.text
            assert cancelled.json()["state"] == "cancelled"
            assert st.application_claimed_by(app.id) == 6

            notices = await client.get("/api/admin/notices", headers=admin)
            assert notices.status_code == 200, notices.text
            payload = notices.json()
            assert payload["notices"]
            unread_ids = [item["id"] for item in payload["notices"] if not item["read"]]
            assert unread_ids
            marked = await client.post(
                "/api/admin/notices/read", headers=admin, json={"ids": unread_ids}
            )
            assert marked.status_code == 200, marked.text
            assert marked.json()["unread"] == 0

            settings_before = await client.get("/api/admin/settings", headers=admin)
            version = settings_before.json()["version"]
            saved = await client.put(
                "/api/admin/settings",
                headers=admin,
                json={
                    "categories": ["Новая категория"],
                    "reasons": ["Причина"],
                    "tariffs": [{"name": "Новая категория", "price": 1000}],
                    "threshold": 45,
                    "bot_welcome": "Добро пожаловать",
                    "expected_version": version,
                    "reason": "Тестовая корректировка",
                },
            )
            assert saved.status_code == 200, saved.text
            assert saved.json()["version"] == version + 1
            after = await client.get("/api/admin/settings", headers=admin)
            assert after.json()["version"] == version + 1
            assert after.json()["threshold"] == 45
            assert after.json()["audit"][0]["reason"] == "Тестовая корректировка"
            stale = await client.put(
                "/api/admin/settings",
                headers=admin,
                json={
                    "categories": [],
                    "reasons": [],
                    "tariffs": [],
                    "threshold": 30,
                    "bot_welcome": "",
                    "expected_version": version,
                    "reason": "Устаревшая форма",
                },
            )
            assert stale.status_code == 409

            note = await client.post(
                f"/api/admin/finance/{app.id}/note",
                headers=admin,
                json={"text": "Проверить поступление"},
            )
            assert note.status_code == 200, note.text
            finance = await client.get(f"/api/admin/requests/{app.id}/finance", headers=admin)
            assert finance.status_code == 200, finance.text
            assert finance.json()["financeNote"] == "Проверить поступление"

        print("PASS: handoff preview/accept, admin handoff list, notices, settings version/audit, finance note")


if __name__ == "__main__":
    asyncio.run(main())
