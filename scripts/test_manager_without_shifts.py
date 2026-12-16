"""Managers use their workspace without shift scheduling."""

import asyncio
import sys
import tempfile
from pathlib import Path

import httpx
from playwright.async_api import async_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot import storage
from bot.config import settings


async def main():
    with tempfile.TemporaryDirectory() as directory:
        settings.crm_database_url = ""
        settings.crm_staff_from_db = False
        settings.crm_use_pg_store = False
        settings.crm_store_primary = False
        settings.crm_normalized_store = False
        settings.webapp_dev_bypass = True
        settings.webapp_production = False
        settings.manager_telegram_ids = "2"
        settings.admin_telegram_ids = "4"
        storage.DATA_DIR = Path(directory)
        storage.DATA_FILE = Path(directory) / "store.json"
        storage.store = storage.MemoryStore()
        storage.store.roles.update({2: "manager", 4: "administrator"})

        assert not hasattr(settings, "manager_shifts_enabled")
        from bot.crm_db import Base
        assert "crm_manager_shifts" not in Base.metadata.tables

        from bot.handlers import routers
        from bot.keyboards import main_menu_kb
        from bot.webapp_api import app

        assert all(router.name != "manager_shift" for router in routers)
        labels = [button.text for row in main_menu_kb("manager").keyboard for button in row]
        assert "Моя смена" not in labels
        assert not any("/shifts" in getattr(route, "path", "") for route in app.routes)

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            client.headers["X-Dev-Manager-Id"] = "2"
            assert (await client.get("/api/manager/bootstrap")).status_code == 200
            assert (await client.get("/api/manager/shifts")).status_code == 404
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(args=["--no-sandbox"])
                page = await browser.new_page(viewport={"width": 960, "height": 900})
                errors = []
                shift_requests = []
                page.on("pageerror", lambda error: errors.append(str(error)))

                async def route_request(route):
                    request = route.request
                    if "/shifts" in request.url:
                        shift_requests.append(request.url)
                    if not request.url.startswith("http://test/"):
                        await route.fulfill(status=200, body="", content_type="application/javascript")
                        return
                    response = await client.request(request.method, request.url, content=request.post_data_buffer)
                    await route.fulfill(status=response.status_code, body=response.content,
                                        content_type=response.headers.get("content-type", "text/plain"))

                await page.route("**/*", route_request)
                await page.goto("http://test/manager-v2", wait_until="networkidle")
                await page.locator('[data-v230="profile"]').first.click()
                assert await page.locator('[data-v230="p31Shifts"]').count() == 0
                assert await page.locator('[data-v230="p31Handoffs"]').count() > 0
                client.headers.pop("X-Dev-Manager-Id")
                client.headers["X-Dev-Admin-Id"] = "4"
                assert (await client.post("/api/admin/shifts", json={})).status_code == 404
                await page.goto("http://test/admin", wait_until="networkidle")
                await page.locator('.ad-main').wait_for()
                assert await page.locator('[data-av="shifts"]').count() == 0
                assert not shift_requests, shift_requests
                assert not errors, errors
                await browser.close()
    print("PASS: shift scheduling removed from bot, API and both panels; regular manager workspace available")


if __name__ == "__main__":
    asyncio.run(main())
