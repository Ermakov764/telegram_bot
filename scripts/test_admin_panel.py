#!/usr/bin/env python3
"""Admin panel API smoke test."""
import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import httpx
from bot import storage
from bot.config import settings


async def main():
    with tempfile.TemporaryDirectory() as directory:
        storage.DATA_DIR = Path(directory)
        storage.DATA_FILE = Path(directory) / "store.json"
        settings.webapp_dev_bypass = True
        settings.webapp_production = False
        settings.manager_telegram_ids = "2,4"
        settings.admin_telegram_ids = "4"
        storage.store = storage.MemoryStore()
        st = storage.store
        st.roles.update({2: "manager", 4: "administrator"})
        app = st.create_application(1)
        app.status = "awaiting_price"
        st._create_work_task("quote", "application", app.id, priority=10)
        import bot.webapp_api as api
        import bot.manager_workspace_api as mwa

        mwa.admin_ids = lambda: {4}
        transport = httpx.ASGITransport(app=api.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            assert (await client.get("/api/admin/bootstrap")).status_code == 401
            headers = {"X-Dev-Admin-Id": "4"}
            boot = await client.get("/api/admin/bootstrap", headers=headers)
            assert boot.status_code == 200, boot.text
            assert boot.json()["counts"]["free"] == 1
            listed = await client.get("/api/admin/requests?free=true", headers=headers)
            assert listed.json()["rows"][0]["id"] == app.id
            assign = await client.post(
                f"/api/admin/requests/{app.id}/assign",
                headers=headers,
                json={"manager_id": 2, "reason": "test"},
            )
            assert assign.status_code == 200, assign.text
            assert storage.store.application_claimed_by(app.id) == 2
            app_with_order = st.create_application(2)
            order = st._create_order_from_application(
                app_with_order,
                manager_id=2,
                actor_id=4,
                actor_role="administrator",
                source="test",
            )
            assert order.application_id == app_with_order.id
            boot_with_order = await client.get("/api/admin/bootstrap", headers=headers)
            assert boot_with_order.status_code == 200, boot_with_order.text
            st.roles[6] = "manager"
            denied_assignment = await client.post(
                f"/api/admin/requests/{app.id}/assign", headers=headers,
                json={"manager_id": 6, "reason": "Нет полномочия"},
            )
            assert denied_assignment.status_code == 422
            issue_mgr = await client.post(
                "/api/manager/workspace/issues",
                headers={"X-Dev-Manager-Id": "2"},
                json={"row": app.id, "issue_type": "Спор", "text": "help"},
            )
            assert issue_mgr.status_code == 200
            issues = await client.get("/api/admin/issues", headers=headers)
            assert len(issues.json()["issues"]) == 1
            ann = await client.post(
                "/api/admin/announce",
                headers=headers,
                json={"manager_ids": [2], "text": "hi"},
            )
            assert ann.status_code == 200
            assert len(storage.store.manager_workspace["2"]["messages"]) == 1
            macro = await client.post(
                "/api/admin/macros",
                headers=headers,
                json={"title": "Привет", "body": "Здравствуйте, {customer}", "role": "customer"},
            )
            assert macro.status_code == 200, macro.text
            g = await client.get(
                "/api/manager/global-message-templates",
                headers={"X-Dev-Manager-Id": "2"},
            )
            assert g.status_code == 200
            assert len(g.json()["customer"]) == 1
            board = await client.get(
                "/api/admin/requests?kind=order&view=board",
                headers=headers,
            )
            assert board.status_code == 200
            assert "lanes" in board.json()
            analytics = await client.get("/api/admin/analytics", headers=headers)
            assert analytics.status_code == 200
            journal = await client.get("/api/admin/journal", headers=headers)
            assert journal.status_code == 200
            threads = await client.get("/api/admin/chat/threads", headers=headers)
            assert threads.status_code == 200
            msg = storage.store.manager_workspace['2']['messages'][0]
            reply = await client.post('/api/admin/chat/threads/2', headers=headers, data={
                'key':'admin-reply', 'text':'Уточнение', 'reply_to':msg['id']
            })
            assert reply.status_code == 200, reply.text
            thread = (await client.get('/api/admin/chat/threads/2', headers=headers)).json()['messages']
            assert thread[-1]['reply_to'] == msg['id']
            dispute = await client.post(
                "/api/admin/disputes",
                headers=headers,
                json={"title": "Тест", "text": "body", "row": app.id},
            )
            assert dispute.status_code == 200, dispute.text
            esc = await client.post(
                f"/api/admin/issues/{dispute.json()['id']}/escalate",
                headers=headers,
                json={"text": "up"},
            )
            assert esc.status_code == 200
            conv = await client.get(
                f"/api/admin/requests/{app.id}/conversation?role=customer",
                headers=headers,
            )
            assert conv.status_code == 200
            fin = await client.get(
                f"/api/admin/requests/{app.id}/finance",
                headers=headers,
            )
            assert fin.status_code == 200
            st.manager_workspace['2']['preferences']['reconcile'] = [app.id]
            from bot.manager_panel import revision
            payload = {'items': [{'id': app.id, 'manager_id': 4, 'expected_version': revision(st, app), 'expected_manager_id': 2}], 'reason': 'Передача'}
            blocked = await client.post('/api/admin/bulk-transfer', headers=headers, json=payload)
            assert blocked.status_code == 200 and not blocked.json()['results'][0]['ok']
            assert st.application_claimed_by(app.id) == 2
            payload['reconcile_ack'] = True
            allowed = await client.post('/api/admin/bulk-transfer', headers=headers, json=payload)
            assert allowed.json()['results'][0]['ok']
            assert app.id not in st.manager_workspace['2']['preferences']['reconcile']
            assert app.id in st.manager_workspace['4']['preferences']['reconcile']
        print("PASS: admin panel bootstrap, assign, issues, announce, macros, board, journal, chat, disputes, conversation, finance")


if __name__ == "__main__":
    asyncio.run(main())
