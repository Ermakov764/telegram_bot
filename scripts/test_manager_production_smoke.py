#!/usr/bin/env python3
"""Optional smoke on deployed manager panel (set MANAGER_PANEL_URL)."""

import json
import os
import sys

URL = (os.environ.get("MANAGER_PANEL_URL") or "").strip().rstrip("/")
HEADERS = {}
if os.environ.get("MANAGER_PANEL_DEV_ID"):
    HEADERS["X-Dev-Manager-Id"] = os.environ["MANAGER_PANEL_DEV_ID"].strip()


def main() -> None:
    if not URL:
        print("SKIP: set MANAGER_PANEL_URL to run production smoke")
        return
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise SystemExit("playwright required: pip install playwright && playwright install chromium")

    results = []
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.set_default_timeout(30000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        try:
            page.goto(URL + "/", wait_until="networkidle", extra_http_headers=HEADERS)
            page.wait_for_selector('[data-nav="tasks"]', timeout=30000)
            for section in ("tasks", "apps", "orders", "finance"):
                page.locator(f'[data-nav="{section}"]').click(timeout=15000)
                page.wait_for_timeout(400)
            overflow = page.evaluate(
                "document.documentElement.scrollWidth - innerWidth"
            )
            assert overflow <= 2, overflow
            assert not errors, errors
            results.append({"result": "PASS", "url": URL, "overflow_px": overflow})
        except Exception as exc:
            results.append(
                {"result": "FAIL", "url": URL, "detail": str(exc)[:500], "errors": errors}
            )
        browser.close()

    print(json.dumps(results, ensure_ascii=False, indent=2))
    if results[0].get("result") != "PASS":
        raise SystemExit(1)
    print("OK: production manager panel smoke")


if __name__ == "__main__":
    main()