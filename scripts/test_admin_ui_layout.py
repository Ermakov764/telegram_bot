"""Admin V1 compact cards, board lanes and header controls keep their layout."""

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


def mock_api() -> str:
    return """() => {
        const longId = 'ee9f6671-ef1c-49e2-a0d0-8c5084d0d130';
        const rows = [
            {id: longId, displayId: '1234', title: 'Очень длинное название заказа с переносами', managerId: '2', status: 'work', statusLabel: 'В работе', amount: 1000, free: false, signals: []},
            {id: 'a404a393-644d-4050-a7cb-282490486d15', displayId: '1235', title: 'Второй заказ', managerId: '2', status: 'work', statusLabel: 'В работе', amount: 2000, free: false, signals: []},
        ];
        window.calls = [];
        window.AdminAPI = {request: async (path, options = {}) => {
            window.calls.push({path, options});
            if (path === '/bootstrap') return {
                admin: {id: '4'}, owner: true, botUsername: 'TestBot',
                managers: [{id: '2', name: 'Менеджер 648467402', apps: 1, orders: 2, verify: 0, review: 0, payout: 0, late: 0, score: 1, scoreReason: '2 заказа'}],
                recommendedManagerId: '2', recommendedReason: '2 заказа',
                executors: [], adminUnread: 0, noticesUnread: 2,
                counts: {free: 0, activeOrders: 2, late: 0, orphan: 0, reconcile: 0},
                reconcileIds: [], statusLabels: {work: 'В работе'},
            };
            if (path.startsWith('/requests?')) {
                const q = new URLSearchParams(path.split('?')[1]);
                if (q.get('view') === 'board') {
                    return {rows, total: 2, lanes: [
                        {label: 'В работе', rows},
                        {label: 'Готово', rows: [rows[1]]},
                    ]};
                }
                return {rows: [], total: 0, lanes: []};
            }
            if (path === '/issues') return {issues: []};
            throw Error(path);
        }};
    }"""


def check_layout(page) -> dict:
    return page.evaluate(
        """() => {
          const rect = (el) => el.getBoundingClientRect();
          const controls = document.querySelector('.ad-header-controls');
          const cards = [...document.querySelectorAll('.ad-lane .ad-card')];
          const opens = cards.map((card) => card.querySelector('.ad-open'));
          const children = opens.map((open) => [...open.children]);
          const stacked = [];
          for (const nodes of children) {
            for (let i = 1; i < nodes.length; i += 1) {
              stacked.push(rect(nodes[i - 1]).bottom <= rect(nodes[i]).top + 1);
            }
          }
          const label = document.querySelector('.ad-header-controls .ad-iconbtn .ad-btn-label');
          const badge = document.querySelector('.ad-header-controls [data-ad="notices"] .ad-badge');
          const navs = [...document.querySelectorAll('.ad-rail button, .ad-bottom button')]
            .filter((button) => rect(button).width > 0);
          const iconSizes = navs.map((button) => button.querySelector('.ad-icon'))
            .filter(Boolean)
            .map((icon) => rect(icon));
          const ownerIcon = document.querySelector('.ad-owner-link .ad-icon');
          return {
            docFits: document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1,
            headerFits: controls.scrollWidth <= controls.clientWidth + 1,
            labelHidden: !!label && getComputedStyle(label).display === 'none',
            badgeVisible: !!badge && getComputedStyle(badge).display !== 'none' && !!badge.textContent.trim(),
            navBorderless: navs.every((button) => ['borderTopWidth', 'borderRightWidth', 'borderBottomWidth', 'borderLeftWidth']
              .every((key) => parseFloat(getComputedStyle(button)[key]) === 0)),
            navFits: navs.every((button) => button.scrollWidth <= button.clientWidth + 1),
            navIconsSized: iconSizes.length === navs.length && iconSizes.every((box) => box.width >= 15 && box.height >= 15),
            ownerIconSized: !!ownerIcon && rect(ownerIcon).width >= 15,
            cardsFit: cards.every((card) => card.scrollWidth <= card.clientWidth + 1),
            opensFit: opens.every((open) => open.scrollHeight <= open.clientHeight + 1),
            childrenBlock: children.flat().every((node) => getComputedStyle(node).display === 'block'),
            stacked: stacked.every(Boolean),
            firstCardId: children[0]?.[0]?.textContent.trim() || '',
            firstCardText: cards[0]?.textContent || '',
          };
        }"""
    )



def main() -> None:
    css = (ADMIN / "admin.css").read_text(encoding="utf-8")
    tokens = index_style()
    script = (ADMIN / "admin.js").read_text(encoding="utf-8")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        for width, height in ((1920, 1030), (1280, 900), (390, 844)):
            page = browser.new_page(
                viewport={"width": width, "height": height}, color_scheme="dark"
            )
            page.set_content(
                '<div id="boot"></div><section id="adRoot" hidden></section>'
                '<dialog id="adDialog"></dialog><div id="adToast" hidden></div>'
            )
            page.add_style_tag(content=tokens)
            page.add_style_tag(content=css)
            page.evaluate(mock_api())
            page.add_script_tag(content=script)
            page.wait_for_selector("#adRoot:not([hidden])", timeout=15000)
            nav = ".ad-bottom" if width <= 850 else ".ad-rail"
            page.locator(f'{nav} [data-ad="page"][data-av="orders"]').first.click()
            page.wait_for_selector(".ad-board", timeout=15000)
            result = check_layout(page)
            assert result["docFits"], (width, result)
            assert result["headerFits"], (width, result)
            assert result["labelHidden"], (width, result)
            assert result["badgeVisible"], (width, result)
            assert result["navBorderless"], (width, result)
            assert result["navFits"], (width, result)
            assert result["navIconsSized"], (width, result)
            assert result["ownerIconSized"], (width, result)
            assert result["cardsFit"], (width, result)
            assert result["opensFit"], (width, result)
            assert result["childrenBlock"], (width, result)
            assert result["stacked"], (width, result)
            assert result["firstCardId"] == "1234", (width, result)
            assert "ee9f6671-ef1c-49e2-a0d0-8c5084d0d130" not in result["firstCardText"], (
                width,
                result,
            )
            page.close()
        browser.close()
    print("PASS: admin V1 board cards, header controls and icon labels keep their layout")


if __name__ == "__main__":
    main()

