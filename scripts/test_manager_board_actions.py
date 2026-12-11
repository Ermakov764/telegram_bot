#!/usr/bin/env python3
"""Manager board actions must update cards without reloading every lane."""

import asyncio
import os
import socket
import sys
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bot.storage as storage
from bot.config import settings


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def configure_test_app():
    directory = tempfile.mkdtemp()
    storage.DATA_DIR = Path(directory)
    storage.DATA_FILE = storage.DATA_DIR / "store.json"
    storage.store = storage.MemoryStore()
    settings.crm_database_url = ""
    settings.crm_staff_from_db = False
    settings.webapp_dev_bypass = True
    settings.webapp_production = False
    settings.manager_telegram_ids = "2"
    settings.bot_token = "123456:test"
    storage.store.roles[2] = "manager"
    st = storage.store

    apps = []
    for index in range(12):
        app = st.create_application(1)
        app.topic = f"Действие на доске {index + 1}"
        app.work_type_name = "Тестовая работа"
        app.description = "Описание тестовой заявки"
        app.customer_deadline_at = "2026-12-20T18:00:00+03:00"
        app.price_rub = 10_000 + index * 1_000
        st.submit_application(app.id)
        apps.append(app)
    for app in apps[:4]:
        st.claim_application(app.id, 2)

    import bot.webapp_api as api

    return api.app


def _is_board_lane_request(url: str) -> bool:
    parsed = urlparse(url)
    qs = parse_qs(parsed.query)
    return (
        parsed.path == "/api/manager/requests"
        and qs.get("board") == ["true"]
        and bool(qs.get("statuses"))
    )


def run_playwright(port: int) -> list[dict]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        detail = "pip install playwright && playwright install chromium"
        if os.environ.get("CI"):
            raise SystemExit(f"playwright required in CI: {detail}")
        return [{"case": "playwright", "result": "SKIP", "detail": detail}]

    results = []
    lane_requests = []
    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=os.environ.get("CHROMIUM_PATH", None),
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        page = browser.new_page(
            viewport={"width": 1440, "height": 950}, color_scheme="dark"
        )
        page.set_default_timeout(20000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on(
            "request",
            lambda request: lane_requests.append(request.url)
            if _is_board_lane_request(request.url)
            else None,
        )
        try:
            page.goto(f"http://127.0.0.1:{port}/", wait_until="networkidle")
            page.locator('[data-nav="tasks"]').click()
            page.locator('[data-view="board"]').click()
            page.wait_for_selector(".lane", state="visible")
            page.wait_for_timeout(700)

            counts = page.evaluate(
                """() => Object.fromEntries(
                  [...document.querySelectorAll('.lane')].map(lane => [
                    lane.dataset.lane,
                    Number(lane.querySelector('.lane-count')?.textContent || 0),
                  ])
                )"""
            )
            assert counts.get("new") == 8, counts
            assert counts.get("quote") == 4, counts

            lane_requests.clear()
            page.locator('.lane[data-lane="new"] [data-next-row]').first.click()
            page.wait_for_selector("#modal[open]", state="visible")
            assert page.locator("#list").get_by_text("Загрузка доски").count() == 0
            assert lane_requests == [], lane_requests

            with page.expect_response(
                lambda response: "/commands" in response.url
                and response.request.method == "POST"
            ) as command_info:
                page.locator("#confirm").click()
            assert command_info.value.status == 200

            page.wait_for_function(
                """() => document.querySelector('.lane[data-lane="new"] .lane-count')?.textContent === '7'
                  && document.querySelector('.lane[data-lane="quote"] .lane-count')?.textContent === '5'"""
            )
            assert page.locator("#list").get_by_text("Загрузка доски").count() == 0
            assert lane_requests == [], lane_requests
            assert not errors, errors
            results.append(
                {
                    "case": "desktop board action",
                    "result": "PASS",
                    "lane_requests_after_action": len(lane_requests),
                    "counts": counts,
                }
            )
        except Exception as exc:
            results.append(
                {
                    "case": "desktop board action",
                    "result": "FAIL",
                    "detail": str(exc)[:500],
                    "lane_requests": lane_requests,
                    "errors": errors,
                }
            )
        finally:
            page.close()
            browser.close()
    return results


async def main() -> None:
    app = configure_test_app()
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    )
    task = asyncio.create_task(server.serve())
    await asyncio.sleep(0.5)
    try:
        results = await asyncio.to_thread(run_playwright, port)
    finally:
        server.should_exit = True
        await task

    failures = [item for item in results if item.get("result") == "FAIL"]
    print(results)
    if failures:
        raise SystemExit(1)
    print("OK: board actions update in place without reloading lanes")


if __name__ == "__main__":
    asyncio.run(main())
