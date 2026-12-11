"""Admin V1 dark/light native controls and primary buttons stay readable."""

from __future__ import annotations

import re
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
ADMIN = ROOT / "webapp" / "admin_v1"


def index_style() -> str:
    html = (ADMIN / "index.html").read_text(encoding="utf-8")
    match = re.search(r"<style>(.*?)</style>", html, re.S)
    assert match, "admin index style block not found"
    return match.group(1)


def main() -> None:
    css = (ADMIN / "admin.css").read_text(encoding="utf-8")
    tokens = index_style()
    expected_accent = {
        "dark": "rgb(59, 111, 214)",
        "light": "rgb(36, 90, 209)",
    }
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        for scheme in ("dark", "light"):
            page = browser.new_page(
                viewport={"width": 900, "height": 700}, color_scheme=scheme
            )
            page.set_content(
                '<section id="adRoot">'
                '<button class="ad-btn primary" id="primary">Сохранить</button>'
                '<select id="select"><option>Один</option><option>Два</option></select>'
                '<input id="date" type="datetime-local">'
                "</section>"
                '<dialog id="adDialog"><button class="ad-btn primary" id="dialogPrimary">ОК</button></dialog>'
            )
            page.add_style_tag(content=tokens)
            page.add_style_tag(content=css)
            select_style = page.eval_on_selector(
                "#select",
                """el => { const s = getComputedStyle(el); return {
                  appearance: s.appearance, backgroundImage: s.backgroundImage,
                  colorScheme: s.colorScheme,
                }; }""",
            )
            date_style = page.eval_on_selector(
                "#date",
                "el => ({colorScheme: getComputedStyle(el).colorScheme})",
            )
            for selector in ("#primary", "#dialogPrimary"):
                button_style = page.eval_on_selector(
                    selector,
                    """el => { const s = getComputedStyle(el); return {
                      color: s.color, backgroundColor: s.backgroundColor,
                      borderColor: s.borderColor,
                    }; }""",
                )
                assert button_style["backgroundColor"] == expected_accent[scheme], button_style
                assert button_style["color"] == "rgb(255, 255, 255)", button_style
            assert select_style["appearance"] == "none", select_style
            assert select_style["backgroundImage"] != "none", select_style
            assert select_style["colorScheme"] == scheme, select_style
            assert date_style["colorScheme"] == scheme, date_style
            page.close()
        browser.close()
    print("PASS: admin V1 native controls and primary buttons follow dark/light theme")


if __name__ == "__main__":
    main()
