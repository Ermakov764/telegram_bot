#!/usr/bin/env python3
"""Production manager shell: responsive overflow smoke (UX-01 partial)."""

import asyncio
import json
import os
import socket
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import uvicorn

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
    settings.webapp_dev_bypass = True
    settings.manager_telegram_ids = "2"
    settings.bot_token = "123456:test"
    storage.store.roles[2] = "manager"
    import bot.webapp_api as api

    return api.app


def run_playwright(port: int) -> list:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        detail = "pip install playwright && playwright install chromium"
        if os.environ.get("CI"):
            raise SystemExit(f"playwright required in CI: {detail}")
        return [{"case": "playwright", "result": "SKIP", "detail": detail}]

    base = f"http://127.0.0.1:{port}/"
    results = []
    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=os.environ.get("CHROMIUM_PATH", None),
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        for w, h in [(390, 844), (768, 1024), (960, 900), (1280, 720)]:
            page = browser.new_page(
                viewport={"width": w, "height": h},
                color_scheme="dark",
                has_touch=w < 1280,
                is_mobile=w < 768,
            )
            page.set_default_timeout(20000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            try:
                page.goto(base, wait_until="networkidle")
                page.wait_for_selector('[data-nav="tasks"]', timeout=20000)
                # Telegram Desktop keeps this class after leaving fullscreen.
                page.evaluate("document.documentElement.classList.add('tg-use-vh')")
                if w < 1280:
                    rail = page.locator(".rail").bounding_box()
                    assert rail and rail["height"] < 120, rail
                    assert rail["y"] > h - 120, rail
                widths = []
                for section in ("tasks", "apps", "orders", "finance"):
                    page.locator(f'[data-nav="{section}"]').click(timeout=8000)
                    page.wait_for_timeout(300)
                    widths.append(
                        page.evaluate("document.documentElement.scrollWidth - innerWidth")
                    )
                overflow = max(widths)
                assert overflow <= 1, widths
                assert not errors, errors
                results.append(
                    {
                        "case": f"{w}x{h} production shell",
                        "result": "PASS",
                        "overflow_px": overflow,
                    }
                )
            except Exception as exc:
                results.append(
                    {
                        "case": f"{w}x{h}",
                        "result": "FAIL",
                        "detail": str(exc)[:500],
                        "errors": errors,
                    }
                )
            page.close()
        browser.close()
    return results


async def main() -> None:
    app = configure_test_app()
    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    serve_task = asyncio.create_task(server.serve())
    await asyncio.sleep(0.4)
    try:
        results = await asyncio.to_thread(run_playwright, port)
    finally:
        server.should_exit = True
        await serve_task

    out = (
        Path(__file__).resolve().parent.parent
        / "docs"
        / "responsive_ux_v29"
        / "tests"
        / "production_results.json"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2))
    failures = [r for r in results if r.get("result") == "FAIL"]
    if failures:
        print(json.dumps(failures, ensure_ascii=False, indent=2))
        raise SystemExit(1)
    print(json.dumps(results, ensure_ascii=False, indent=2))
    print("OK: responsive production shell smoke")


if __name__ == "__main__":
    asyncio.run(main())