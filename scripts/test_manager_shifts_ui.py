"""Exercise the manager shift controls with the real panel and API."""

import asyncio
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from playwright.async_api import async_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot import storage
from bot.config import settings
from bot.staff_registry import upsert_staff_role


async def main():
    with tempfile.TemporaryDirectory() as directory:
        settings.manager_shifts_enabled = True
        settings.crm_database_url = "sqlite:///" + str(Path(directory) / "shifts.sqlite")
        settings.crm_staff_from_db = True
        settings.crm_use_pg_store = settings.crm_store_primary = settings.crm_normalized_store = False
        settings.webapp_dev_bypass = True
        settings.webapp_production = False
        storage.DATA_DIR = Path(directory)
        storage.DATA_FILE = Path(directory) / "store.json"
        storage.store = storage.MemoryStore()
        storage.store.roles.update({2: "manager", 4: "administrator"})
        upsert_staff_role(telegram_id=4, role="administrator")
        upsert_staff_role(telegram_id=2, role="manager")
        from bot.manager_shifts import create_shift
        from bot.webapp_api import app

        now = datetime.now(ZoneInfo("Europe/Moscow")).replace(tzinfo=None)
        create_shift(actor_id=4, manager_id=2, start_local=now - timedelta(minutes=5),
                     end_local=now + timedelta(hours=1), zone="Europe/Moscow", reason="График")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                    base_url="http://test", headers={"X-Dev-Manager-Id": "2"}) as client:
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
                    response = await client.request(request.method, request.url,
                                                    content=request.post_data_buffer,
                                                    headers={"Content-Type": request.headers.get("content-type", "application/json")})
                    await route.fulfill(status=response.status_code, body=response.content,
                                        content_type=response.headers.get("content-type", "text/plain"))

                await page.route("**/*", route_request)
                await page.goto("http://test/manager-v2", wait_until="networkidle")
                await page.locator('[data-v230="profile"]').first.click()
                await page.locator('[data-v230="p31Shifts"]').click()
                for label in ("Начать смену", "Перерыв", "Вернуться к работе", "Закончить работу", "Завершить смену"):
                    await page.locator('#v230Dialog').get_by_role("button", name=label, exact=True).click()
                await page.locator('#v230Dialog strong', has_text="Завершена").wait_for()
                assert not errors, errors
                overflow = await page.evaluate("document.documentElement.scrollWidth - innerWidth")
                assert overflow <= 2, overflow
                await page.close()
                client.headers.pop("X-Dev-Manager-Id")
                client.headers["X-Dev-Admin-Id"] = "4"
                page = await browser.new_page(viewport={"width": 390, "height": 844})
                page.on("pageerror", lambda error: errors.append(str(error)))
                await page.route("**/*", route_request)
                await page.goto("http://test/admin", wait_until="networkidle")
                await page.locator('.ad-bottom [data-av="more"]').click()
                await page.locator('#adContent [data-av="shifts"]').click()
                await page.locator('[data-ad="shiftNew"]').click()
                tomorrow = now + timedelta(days=1)
                await page.locator('#shiftStart').fill(tomorrow.strftime("%Y-%m-%dT08:00"))
                await page.locator('#shiftEnd').fill(tomorrow.strftime("%Y-%m-%dT20:00"))
                await page.locator('#shiftRepeatCount').fill("2")
                await page.locator('[data-ad="shiftSave"]').click()
                await page.locator('#adDialog').wait_for(state="hidden")
                await page.locator('#adContent').get_by_text("Периоды без дежурного").wait_for()
                assert await page.locator('[data-ad="shiftAction"]').count() == 2
                await page.locator('[data-ad="shiftEdit"]').first.click()
                await page.locator('#shiftReason').fill("Перенос начала")
                await page.locator('#shiftStart').fill(tomorrow.strftime("%Y-%m-%dT09:00"))
                await page.locator('[data-ad="shiftSave"]').click()
                await page.locator('#adDialog').wait_for(state="hidden")
                await page.locator('#adContent').get_by_text("Перенос начала", exact=False).wait_for()
                assert not errors, errors
                await browser.close()
    print("PASS: real manager shift lifecycle and admin recurring schedule at 390px")


if __name__ == "__main__":
    asyncio.run(main())
