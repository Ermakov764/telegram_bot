"""Runtime smoke for previously dead administrator actions."""

from pathlib import Path
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    script = (ROOT / "webapp/admin_v1/admin.js").read_text(encoding="utf-8")
    css = (ROOT / "webapp/admin_v1/admin.css").read_text(encoding="utf-8")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.set_content(
            '<div id="boot"></div><section id="adRoot" hidden></section>'
            '<dialog id="adDialog"></dialog><div id="adToast" hidden></div>'
        )
        page.add_style_tag(content=css)
        page.evaluate(
            """() => {
                window.calls = [];
                window.AdminAPI = {request: async (path, options = {}) => {
                    window.calls.push({path, options});
                    if (path === '/bootstrap') return {
                        admin: {id: '4'}, owner: false, botUsername: 'TestBot',
                        managers: [
                            {id: '2', name: 'Менеджер 2', apps: 1, orders: 0, verify: 0, review: 0, payout: 0, late: 0, score: 1, scoreReason: '1 заявка'},
                            {id: '3', name: 'Менеджер 3', apps: 0, orders: 0, verify: 0, review: 0, payout: 0, late: 0, score: 0, scoreReason: '0 задач'},
                        ],
                        recommendedManagerId: '3', recommendedReason: '0 задач',
                        executors: [], adminUnread: 0, noticesUnread: 2,
                        counts: {free: 1, activeOrders: 1, late: 0, orphan: 0, reconcile: 0},
                        reconcileIds: [], statusLabels: {new: 'Новая заявка', verify: 'Проверить оплату'},
                    };
                    if (path.startsWith('/requests?')) {
                        const q = new URLSearchParams(path.split('?')[1]);
                        return {rows: [{id: 'A-1', displayId: 'A-1', title: 'Заявка', person: 'Клиент', managerId: q.get('manager_id') || null, status: 'new', statusLabel: 'Новая заявка', kind: 'app', amount: 0, free: !q.get('manager_id'), signals: []}], total: 1, lanes: []};
                    }
                    if (path === '/issues') return {issues: []};
                    if (path === '/notices') return {unread: 2, notices: [
                        {id: 'n1', type: 'unassigned', title: 'Свободная заявка', text: 'Нужен менеджер', row: 'A-1', object: 'A-1', action: 'detail', read: false},
                        {id: 'n2', type: 'finance', title: 'Сверка', text: 'Проверьте перевод', row: '', object: '', action: 'handoffs', read: false},
                    ]};
                    if (path === '/notices/read') return {ok: true, unread: 0};
                    if (path === '/settings' && !options.method) return {
                        categories: ['Работа'], reasons: ['Причина'], tariffs: [], threshold: 30,
                        bot_welcome: 'Добро пожаловать', version: 0, audit: [],
                    };
                    if (path === '/settings' && options.method === 'PUT') return {version: 1};
                    if (path === '/settings/registry') return {
                        version: 0,
                        tariffs: [],
                        parameters: [
                            {key: 'payment.first_min_percent', label: 'Первый платёж, %', group: 'payment', type: 'int', minimum: 1, maximum: 100, value: 50, default: 50},
                            {key: 'sla.quote_minutes', label: 'SLA цены, мин', group: 'sla', type: 'int', minimum: 1, maximum: 1440, value: 10, default: 10},
                        ],
                    };
                    if (path.startsWith('/settings/') && options.method === 'PATCH') return {ok: true};
                    if (path === '/api/admin/handoffs') return {handoffs: []};
                    if (path === '/journal') return {entries: []};
                    if (path === '/macros') return {macros: []};
                    if (path === '/announcements') return {announcements: []};
                    if (path === '/analytics') return {managers: [], transferCount: 0, openIssues: 0, maxObjects: 1, maxTasks: 1};
                    if (path === '/health') return {items: []};
                    throw Error(path);
                }};
            }"""
        )
        page.add_script_tag(content=script)
        page.locator(".ad-rail [data-ad=page][data-av=settings]").click()
        page.locator("#settingsForm").wait_for()
        page.locator('[data-ad="settingsSave"]').click()
        page.wait_for_function(
            "window.calls.some(c => c.path === '/settings' && c.options.method === 'PUT')"
        )
        saved = page.evaluate(
            "window.calls.find(c => c.path === '/settings' && c.options.method === 'PUT').options.body"
        )
        assert saved["expected_version"] == 0 and saved["reason"]

        page.locator(".ad-rail [data-ad=page][data-av=orders]").click()
        page.wait_for_function("window.calls.some(c => c.path.includes('kind=order'))")
        page.locator('[data-ad="archive"]').click()
        page.wait_for_function(
            "window.calls.some(c => c.path.includes('kind=order') && c.path.includes('include_closed=true'))"
        )

        page.locator(".ad-rail [data-ad=page][data-av=team]").click()
        page.locator('[data-ad="bulk"][data-av="2"]').click()
        page.locator("#adBulkSource").wait_for()
        assert page.locator("#adBulkSource").input_value() == "2"
        bulk_call = page.evaluate(
            "window.calls.filter(c => c.path.startsWith('/requests?')).at(-1).path"
        )
        assert parse_qs(urlparse(bulk_call).query)["manager_id"] == ["2"]
        page.locator('.ad-dfoot [data-ad="closeDlg"]').click()

        page.locator(".ad-header-controls [data-ad=notices]").click()
        page.get_by_text("Свободная заявка").wait_for()
        page.locator('[data-ad="noticesReadAll"]').click()
        page.wait_for_function(
            "window.calls.some(c => c.path === '/notices/read' && c.options.body.ids.length === 2)"
        )

        page.locator(".ad-rail [data-ad=page][data-av=apps]").click()
        page.locator('[data-ad="rowMenu"]').first.click()
        page.locator('[data-ad="bulkBeginOne"]').wait_for()
        page.locator('[data-ad="bulkBeginOne"]').click()
        page.locator("#adBulkSource").wait_for()
        browser.close()
    print("PASS: settings save, archive, bulk source, row menu and notices run in the admin UI")


if __name__ == "__main__":
    main()

