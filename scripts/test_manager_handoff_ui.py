"""Manager handoff UI smoke with the real manager panel and API."""

import asyncio
import sys
import tempfile
from pathlib import Path

import httpx
from playwright.async_api import async_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot import storage
from bot.config import settings


def make_owned_app(st, customer_id: int, manager_id: int):
    app = st.create_application(customer_id)
    app.status = "awaiting_price"
    app.topic = "Заявка для передачи"
    st._create_work_task("quote", "application", app.id, priority=10)
    ok, error = st.claim_application(app.id, manager_id)
    assert ok, error
    return app


async def main():
    with tempfile.TemporaryDirectory() as directory:
        settings.crm_database_url = ""
        settings.crm_staff_from_db = False
        settings.webapp_dev_bypass = True
        settings.webapp_production = False
        settings.manager_telegram_ids = "2,6"
        settings.admin_telegram_ids = "4"
        storage.DATA_DIR = Path(directory)
        storage.DATA_FILE = Path(directory) / "store.json"
        storage.store = storage.MemoryStore()
        storage.store.roles.update({2: "manager", 6: "manager", 4: "administrator"})
        app = make_owned_app(storage.store, 1, 2)
        from bot.webapp_api import app as webapp

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=webapp),
            base_url="http://test",
            headers={"X-Dev-Manager-Id": "2"},
        ) as client:
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(args=["--no-sandbox"])
                page = await browser.new_page(viewport={"width": 390, "height": 844})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))

                async def route_request(route):
                    request = route.request
                    if not request.url.startswith("http://test/"):
                        await route.fulfill(status=200, body="", content_type="application/javascript")
                        return
                    response = await client.request(
                        request.method,
                        request.url,
                        content=request.post_data_buffer,
                        headers={"Content-Type": request.headers.get("content-type", "application/json")},
                    )
                    await route.fulfill(
                        status=response.status_code,
                        body=response.content,
                        content_type=response.headers.get("content-type", "text/plain"),
                    )

                await page.route("**/*", route_request)
                await page.goto("http://test/manager-v2", wait_until="networkidle")
                await page.locator('[data-v230="profile"]').first.click()
                await page.locator('[data-v230="p31Handoffs"]').click()
                await page.locator("#v230Dialog").get_by_text("Передача заявок").first.wait_for()
                await page.locator('[data-v230="p31HandoffCreate"]').click()
                await page.locator("#workspaceHandoff").wait_for()
                await page.locator('input[name="handoffObject"]').first.check()
                await page.locator("#handoffRecipient").select_option("6")
                await page.locator("#handoffReason").fill("Передача смены")
                await page.locator('button[form="workspaceHandoff"]').click()
                await page.locator("#v230Dialog").get_by_text("Проверка передачи").wait_for()
                await page.locator('[data-v230="p31HandoffConfirm"]').click()
                await page.locator("#v230Dialog").get_by_text("ожидает принятия").wait_for()
                assert not errors, errors
                client.headers["X-Dev-Manager-Id"] = "6"
                incoming = await client.get("/api/manager/handoffs")
                assert incoming.status_code == 200, incoming.text
                assert incoming.json()["incoming"], incoming.text
                assert incoming.json()["incoming"][0]["items"][0]["id"] == app.id
                await page.close()
                page = await browser.new_page(viewport={"width": 390, "height": 844})
                page.on("pageerror", lambda error: errors.append(str(error)))
                await page.route("**/*", route_request)
                await page.goto("http://test/manager-v2", wait_until="networkidle")
                await page.locator('[data-v230="profile"]').first.click()
                await page.locator('[data-v230="p31Handoffs"]').click()
                await page.locator('[data-v230="p31HandoffAccept"]').click()
                await page.locator("#v230Dialog").get_by_text("принята").first.wait_for()
                assert storage.store.application_claimed_by(app.id) == 6
                assert not errors, errors
                await browser.close()
    print("PASS: manager handoff create, incoming preview and recipient acceptance at 390px")


if __name__ == "__main__":
    asyncio.run(main())
