#!/usr/bin/env python3
"""Production manager shell: responsive overflow smoke (UX-01 partial)."""

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx

import bot.storage as storage
from bot.config import settings


async def fetch_shell() -> str:
    with tempfile.TemporaryDirectory() as directory:
        storage.DATA_DIR = Path(directory)
        storage.DATA_FILE = storage.DATA_DIR / "store.json"
        storage.store = storage.MemoryStore()
        settings.webapp_dev_bypass = True
        settings.manager_telegram_ids = "2"
        settings.bot_token = "123456:test"
        import bot.webapp_api as api

        transport = httpx.ASGITransport(app=api.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/")
            assert response.status_code == 200
            return response.text


def run_playwright(html: str) -> list:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return [{"case": "playwright", "result": "SKIP", "detail": "pip install playwright"}]

    results = []
    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=os.environ.get("CHROMIUM_PATH", None),
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        for w, h in [(390, 844), (768, 1024), (1280, 720)]:
            page = browser.new_page(
                viewport={"width": w, "height": h},
                color_scheme="dark",
                has_touch=w < 1280,
                is_mobile=w < 768,
            )
            page.set_default_timeout(15000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            try:
                page.goto("about:blank")
                page.set_content(html)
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
    html = await fetch_shell()
    results = run_playwright(html)
    out = Path(__file__).resolve().parent.parent / "docs" / "responsive_ux_v29" / "tests" / "production_results.json"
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