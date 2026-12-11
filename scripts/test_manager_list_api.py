#!/usr/bin/env python3
"""UX-03: server list pagination and search across full store."""

import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx

import bot.storage as storage
from bot.config import settings


async def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        storage.DATA_DIR = Path(directory)
        storage.DATA_FILE = storage.DATA_DIR / "store.json"
        storage.store = storage.MemoryStore()
        st = storage.store
        settings.manager_telegram_ids = "2"
        settings.webapp_dev_bypass = True
        settings.bot_token = "123456:test"
        st.roles[2] = "manager"

        import bot.webapp_api as api

        mgr = 2
        for i in range(260):
            app = st.create_application(1)
            app.topic = f"Заявка {i:03d}"
            if i % 3 == 0:
                app.topic = f"Поиск-альфа {i:03d}"
            st.submit_application(app.id)
            if i < 30:
                st.claim_application(app.id, mgr)

        transport = httpx.ASGITransport(app=api.app)
        headers = {"X-Dev-Manager-Id": "2"}
        async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=headers) as client:
            page1 = await client.get(
                "/api/manager/requests",
                params={"panel": "apps", "filter": "all", "limit": 12, "offset": 0},
            )
            assert page1.status_code == 200, page1.text
            data1 = page1.json()
            assert data1["total"] >= 30
            assert len(data1["rows"]) == 12

            search = await client.get(
                "/api/manager/requests",
                params={"panel": "apps", "filter": "all", "search": "альфа", "limit": 50},
            )
            assert search.status_code == 200
            found = search.json()
            assert found["total"] >= 80
            assert all("альфа" in (r.get("title") or "").lower() for r in found["rows"])

            draft = await client.put(
                f"/api/manager/requests/{data1['rows'][0]['id']}/quote-draft",
                json={"values": {"orderTitle": "Test", "orderDesc": "x"}},
                headers={"If-Match": str(data1["rows"][0]["version"])},
            )
            assert draft.status_code == 200, draft.text
            body = draft.json()
            assert body["quoteDraft"]["values"]["orderTitle"] == "Test"
            assert body["quoteDraft"]["base_revision"]

            multi = await client.get(
                "/api/manager/requests",
                params={
                    "panel": "apps",
                    "ui_filter": "all",
                    "statuses": "new,quote",
                    "limit": 5,
                },
            )
            assert multi.status_code == 200
            multi_data = multi.json()
            assert all(
                r["status"] in ("new", "quote") for r in multi_data["rows"]
            )
            assert multi_data["total"] == (
                multi_data["statusCounts"].get("new", 0)
                + multi_data["statusCounts"].get("quote", 0)
            )

            quote_only = await client.get(
                "/api/manager/requests",
                params={
                    "panel": "apps",
                    "ui_filter": "all",
                    "statuses": "quote",
                    "limit": 50,
                },
            )
            assert quote_only.status_code == 200
            quote_data = quote_only.json()
            assert quote_data["total"] > 0
            assert quote_data["total"] == quote_data["statusCounts"].get("quote", 0)
            assert all(r["status"] == "quote" for r in quote_data["rows"])

            stale = await client.put(
                f"/api/manager/requests/{data1['rows'][0]['id']}/quote-draft",
                json={"values": {"orderTitle": "Stale"}},
                headers={"If-Match": "0"},
            )
            assert stale.status_code == 409

            closed_app = st.create_application(1)
            closed_app.topic = "Закрытая заявка"
            st.submit_application(closed_app.id)
            st.claim_application(closed_app.id, mgr)
            closed_app.status = "closed"
            st.save()
            closed = await client.get(
                "/api/manager/requests",
                params={
                    "panel": "apps",
                    "ui_filter": "mine",
                    "statuses": "closed",
                    "board": "true",
                    "limit": 50,
                },
            )
            assert closed.status_code == 200, closed.text
            closed_data = closed.json()
            assert closed_data["total"] == 1, closed_data
            assert closed_data["rows"][0]["id"] == closed_app.id
            assert closed_data["rows"][0]["status"] == "closed"

        print("OK: manager list API pagination and quote draft endpoint")


if __name__ == "__main__":
    asyncio.run(main())