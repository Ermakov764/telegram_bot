"""Owner can create an invitation and approve a claimed one in the admin panel."""

from pathlib import Path

from playwright.sync_api import sync_playwright


def main() -> None:
    script = Path("webapp/admin_v1/admin.js").read_text(encoding="utf-8")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.set_content(
            '<div id="boot"></div><section id="adRoot" hidden></section>'
            '<dialog id="adDialog"></dialog><div id="adToast" hidden></div>'
        )
        page.add_style_tag(content=Path("webapp/admin_v1/admin.css").read_text())
        page.evaluate("""() => {
            window.invites = [];
            window.calls = [];
            window.confirm = () => true;
            window.AdminAPI = {request: async (path, options = {}) => {
                window.calls.push({path, options});
                if (path === '/bootstrap') return {owner: true, botUsername: 'TestBot', managers: [], counts: {}, statusLabels: {}};
                if (path.startsWith('/requests?')) return {rows: []};
                if (path === '/issues') return {issues: []};
                if (path === '/api/owner/staff') return {staff: []};
                if (path === '/api/owner/staff/audit') return {events: []};
                if (path === '/api/owner/invitations' && !options.method) return {invitations: window.invites};
                if (path === '/api/owner/invitations' && options.method === 'POST') {
                    window.invites.push({id: 'invite-1', name: options.body.name, role: options.body.role,
                        state: 'claimed', claimed_id: options.body.bound_id, expires_at: '2027-01-01'});
                    return {id: 'invite-1', token: 'secret-token', expires_at: '2027-01-01'};
                }
                if (path.endsWith('/approve')) {
                    window.invites[0].state = 'approved';
                    return {id: 'invite-1'};
                }
                throw Error(path);
            }};
        }""")
        page.add_script_tag(content=script)
        page.locator('.ad-bottom [data-ad="page"][data-av="more"]').click()
        page.locator('#adContent [data-ad="page"][data-av="access"]').click()
        page.get_by_text("Приглашений пока нет").wait_for()
        page.locator('[data-ad="ownerInvite"]').click()
        page.locator("#ownerInviteName").fill("Иван")
        page.locator("#ownerInviteId").fill("9000000000003")
        page.locator('[data-ad="ownerInviteSave"]').click()
        page.locator("#inviteLink").wait_for()
        assert page.locator("#inviteLink").input_value() == "https://t.me/TestBot?start=staff_secret-token"
        sent = page.evaluate("window.calls.find(c => c.options.method === 'POST' && c.path === '/api/owner/invitations')")
        assert sent["options"]["body"]["bound_id"] == "9000000000003"
        page.locator('[data-ad="closeDlg"]').first.click()
        page.locator('.ad-bottom [data-ad="page"][data-av="more"]').click()
        page.locator('#adContent [data-ad="page"][data-av="access"]').click()
        page.locator('[data-ad="ownerApprove"]').click()
        page.wait_for_function("window.invites[0].state === 'approved'")
        assert page.locator('[data-ad="ownerApprove"]').count() == 0
        browser.close()
    print("PASS: owner invitation and approval UI at 390px")


if __name__ == "__main__":
    main()
