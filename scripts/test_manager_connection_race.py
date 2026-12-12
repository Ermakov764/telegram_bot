#!/usr/bin/env python3
"""A navigation click must not turn a live manager connection offline.

The old client invalidated every in-flight HTTP response on row/back clicks.
A delayed ``/api/manager/events`` response was then treated as a transport
failure, which set ``serverConnected=false`` and blocked chat submits with
"Нет связи с сервером". This test keeps that response deliberately slow.
"""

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
    app.topic = "Проверка связи и навигации"
    st._create_work_task("quote", "application", app.id, priority=10)
    ok, error = st.claim_application(app.id, manager_id)
    assert ok, error
    return app


async def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        settings.crm_database_url = ""
        settings.crm_staff_from_db = False
        settings.webapp_dev_bypass = True
        settings.webapp_production = False
        settings.manager_telegram_ids = "2"
        settings.bot_token = "123456:test"
        storage.DATA_DIR = Path(directory)
        storage.DATA_FILE = Path(directory) / "store.json"
        storage.store = storage.MemoryStore()
        storage.store.roles[2] = "manager"

        from bot.webapp_api import app as webapp

        make_owned_app(storage.store, 1, 2)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=webapp),
            base_url="http://test",
            headers={"X-Dev-Manager-Id": "2"},
        ) as client:
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(args=["--no-sandbox"])
                context = await browser.new_context(
                    viewport={"width": 1920, "height": 1020},
                    color_scheme="dark",
                    bypass_csp=True,
                )
                page = await context.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))

                async def route_request(route):
                    request = route.request
                    if not request.url.startswith("http://test/"):
                        await route.fulfill(
                            status=200,
                            body="",
                            content_type="application/javascript",
                        )
                        return
                    response = await client.request(
                        request.method,
                        request.url,
                        content=request.post_data_buffer,
                        headers={
                            "Content-Type": request.headers.get(
                                "content-type", "application/json"
                            )
                        },
                    )
                    await route.fulfill(
                        status=response.status_code,
                        body=response.content,
                        content_type=response.headers.get(
                            "content-type", "text/plain"
                        ),
                    )

                await page.route("**/*", route_request)
                await page.goto("http://test/manager-v2", wait_until="networkidle")
                await page.wait_for_selector("[data-row]", timeout=20000)

                # A small board is loaded in one request, not one per stage.
                await page.evaluate(
                    """() => {
                      window.__boardCalls = [];
                      const original = ManagerAPI.listRequests;
                      window.ManagerAPI = Object.assign({}, ManagerAPI, {
                        listRequests(options = {}) {
                          if (options.board) window.__boardCalls.push({...options});
                          return original(options);
                        },
                      });
                    }"""
                )
                await page.locator('[data-nav="apps"]').click()
                await page.wait_for_selector(".stage-strip", timeout=20000)
                await page.wait_for_timeout(500)
                board_calls = await page.evaluate("window.__boardCalls")
                assert len(board_calls) == 1, board_calls
                assert board_calls[0]["board"] is True, board_calls
                assert "," in board_calls[0]["statuses"], board_calls

                # Hold the event poll response like a slow mobile tunnel.
                await page.evaluate(
                    """() => {
                      window.__eventsInFlight = 0;
                      const original = window.fetch.bind(window);
                      window.fetch = (input, init) => {
                        if (String(input).includes('/api/manager/events')) {
                          window.__eventsInFlight += 1;
                          return new Promise((resolve, reject) => {
                            setTimeout(() => original(input, init)
                              .then(resolve, reject)
                              .finally(() => { window.__eventsInFlight -= 1; }), 3000);
                          });
                        }
                        return original(input, init);
                      };
                    }"""
                )
                await page.evaluate("schedulePoll(0)")
                await page.wait_for_function(
                    "window.__eventsInFlight === 1", timeout=10000
                )

                await page.locator("[data-row]").first.click()
                # Also exercise the explicit stale-response guard used by the
                # old navigation code.
                await page.evaluate("ManagerAPI.bumpHttpGeneration()")
                await page.wait_for_timeout(4200)

                state = await page.evaluate(
                    """() => ({
                      connected: typeof serverConnected === 'undefined' ? null : serverConnected,
                      offline: document.body.classList.contains('server-offline'),
                      banner: document.querySelector('#connectionBanner')?.textContent || '',
                      bannerHidden: document.querySelector('#connectionBanner')?.hidden,
                      detail: !!document.querySelector('.detailPanel'),
                    })"""
                )
                assert state["connected"] is True, state
                assert state["offline"] is False, state
                assert state["bannerHidden"] is True, state
                assert state["detail"] is True, state
                assert not errors, errors

                recovered = await page.evaluate(
                    """async () => {
                      serverConnected = false;
                      document.body.classList.add('server-offline');
                      const ok = await ensureServerConnection(15000);
                      return {
                        ok,
                        connected: serverConnected,
                        offline: document.body.classList.contains('server-offline'),
                      };
                    }"""
                )
                assert recovered == {
                    "ok": True,
                    "connected": True,
                    "offline": False,
                }, recovered
                await browser.close()

    print("OK: navigation and stale responses keep a live connection usable")


if __name__ == "__main__":
    asyncio.run(main())
