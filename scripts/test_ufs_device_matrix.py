#!/usr/bin/env python3
"""§10 device matrix surrogate — Chromium viewports from remediation doc."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VIEWPORTS = [
    (320, 568),
    (360, 640),
    (375, 667),
    (390, 844),
    (430, 932),
    (540, 720),
    (844, 390),
    (768, 1024),
    (820, 1180),
    (1024, 768),
    (1180, 820),
    (1280, 720),
    (1920, 1080),
]


def main() -> int:
    if os.environ.get("SKIP_PLAYWRIGHT", "0") == "1":
        print("SKIP device matrix")
        return 0
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("SKIP playwright not installed")
        return 0

    html = ROOT / "webapp/manager_v2/index.html"
    overflow = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        for w, h in VIEWPORTS:
            page = browser.new_page(viewport={"width": w, "height": h})
            page.goto(html.as_uri())
            page.wait_for_timeout(300)
            if page.evaluate(
                "() => Math.max(document.body.scrollWidth, document.documentElement.scrollWidth) > window.innerWidth + 12"
            ):
                overflow.append(f"{w}x{h}")
        browser.close()
    if overflow:
        print(f"FAIL overflow: {', '.join(overflow)}")
        return 1
    print(f"OK device matrix {len(VIEWPORTS)} viewports")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())