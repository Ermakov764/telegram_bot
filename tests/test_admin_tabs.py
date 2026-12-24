"""Exercise administrator tabs against real API responses in an isolated store."""
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright, expect


@pytest.fixture
def admin_client(monkeypatch, tmp_path):
    from bot import storage
    from bot.config import settings

    for key, value in {
        'crm_database_url': '', 'crm_use_pg_store': False,
        'crm_store_primary': False, 'crm_normalized_store': False,
        'crm_staff_from_db': False, 'redis_url': '', 'ufs_enabled': False,
        'webapp_production': False, 'webapp_dev_bypass': True,
        'manager_telegram_ids': '2,6', 'admin_telegram_ids': '4',
        'executor_telegram_ids': '8', 'superuser_telegram_id': '99',
        'developer_telegram_ids': '',
    }.items():
        monkeypatch.setattr(settings, key, value)
    monkeypatch.setattr(storage, 'DATA_DIR', tmp_path)
    monkeypatch.setattr(storage, 'DATA_FILE', tmp_path / 'store.json')
    monkeypatch.setattr(storage, 'store', storage.MemoryStore())
    store = storage.store
    store.roles.update({2: 'manager', 6: 'manager', 4: 'administrator', 8: 'executor'})
    for customer, manager in [(10, None), (11, 2), (12, 6)]:
        application = store.create_application(customer)
        application.topic = f'Проверка {customer}'
        application.status = 'awaiting_price'
        store._create_work_task('quote', 'application', application.id, priority=10)
        if manager:
            assert store.claim_application(application.id, manager)[0]
            order = store._create_order_from_application(
                application, manager_id=manager, actor_id=4,
                actor_role='administrator', source='test',
            )
            order.executor_telegram_id = 8
    from bot.webapp_api import app
    client = TestClient(app)
    client.headers['X-Dev-Admin-Id'] = '4'
    yield client
    client.close()


@pytest.mark.parametrize('width', [1280, 390])
def test_all_admin_tabs_and_nested_views(admin_client, width):
    errors = []
    responses = []
    root = Path(__file__).resolve().parents[1]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=['--no-sandbox'])
        page = browser.new_page(viewport={'width': width, 'height': 900})
        page.on('pageerror', lambda error: errors.append(str(error)))

        def serve(route):
            url = urlsplit(route.request.url)
            if url.path.startswith('/api/'):
                response = admin_client.request(
                    route.request.method, url.path + ('?' + url.query if url.query else ''),
                    content=route.request.post_data,
                    headers={'Content-Type': route.request.headers.get('content-type', 'application/json')},
                )
                responses.append((url.path, response.status_code))
                route.fulfill(status=response.status_code, body=response.content, content_type='application/json')
                return
            if url.path == '/admin':
                html = (root / 'webapp/admin/index.html').read_text().replace('<head>', '<head><meta name="dev-admin-id" content="4">')
                route.fulfill(body=html, content_type='text/html')
                return
            for prefix, directory in [('/admin-static/', 'admin'), ('/shared-static/', 'shared'), ('/manager-static/', 'manager')]:
                if url.path.startswith(prefix):
                    route.fulfill(path=str(root / 'webapp' / directory / url.path.removeprefix(prefix)))
                    return
            route.abort()

        page.route('**/*', serve)
        page.goto('http://admin.test/admin')
        expect(page.locator('#adContent')).to_contain_text('Свободные заявки')
        keys = page.locator('.ad-rail [data-ad="page"]').evaluate_all('(nodes) => nodes.map(n => n.dataset.av)')
        assert len(keys) == 17

        def navigate(key):
            if width < 600:
                page.locator('.ad-bottom [data-av="more"]').click()
                page.locator(f'#adContent [data-ad="page"][data-av="{key}"]').click()
            else:
                page.locator(f'.ad-rail [data-ad="page"][data-av="{key}"]').click()
            expect(page.locator('#adContent')).not_to_be_empty()
            expect(page.locator('#adContent')).not_to_contain_text('Не удалось загрузить раздел')

        for key in keys:
            navigate(key)
        assert not page.locator('[data-av="access"]').count()
        navigate('orders')
        for view in ['table', 'list', 'board']:
            page.locator(f'[data-ad="orderView"][data-av="{view}"]').click()
            expect(page.locator('#adResults')).to_be_visible()
        page.locator('#adContent [data-ad="detail"]').first.click()
        for tab in ['overview', 'stages', 'files', 'finance', 'history']:
            page.locator(f'#adDialog [data-ad="detailTab"][data-av$="|{tab}"]').first.click()
            expect(page.locator('#adDialog')).to_be_visible()
        page.locator('#adDialog [data-ad="closeDlg"]').first.click()
        navigate('team')
        page.locator('[data-ad="mgrProfile"]').first.click()
        for tab in ['overview', 'apps', 'orders', 'tasks', 'transfers', 'issues', 'history']:
            page.locator(f'#adDialog [data-ad="mgrProfileTab"][data-av$="|{tab}"]').click()
            expect(page.locator('#adDialog')).to_be_visible()
        page.locator('#adDialog [data-ad="closeDlg"]').first.click()
        navigate('analytics')
        page.locator('[data-ad="ordersMgr"][data-av="2"]').click()
        expect(page.locator('#adOrderOwner')).to_have_value('2')
        page.locator('#adQuery').press_sequentially('Проверка', delay=100)
        expect(page.locator('#adQuery')).to_have_value('Проверка')
        expect(page.locator('#adQuery')).to_be_focused()
        page.evaluate("""() => {
            window.originalAdminRequest = window.AdminAPI.request;
            window.AdminAPI.request = async (path, options) => {
                if (path.startsWith('/requests?')) {
                    const data = await window.originalAdminRequest(path, options);
                    await new Promise(resolve => { window.releaseAdminRows = resolve; });
                    return data;
                }
                return window.originalAdminRequest(path, options);
            };
        }""")
        page.locator('[data-ad="orderView"][data-av="table"]').click()
        page.wait_for_function('Boolean(window.releaseAdminRows)')
        navigate('team')
        page.evaluate('window.releaseAdminRows()')
        expect(page.locator('#adContent [data-ad="mgrProfile"]')).to_have_count(2)
        expect(page.locator('#adOrderOwner')).to_have_count(0)
        page.evaluate('() => { window.AdminAPI.request = window.originalAdminRequest; }')
        page.evaluate("""() => {
            window.AdminAPI.request = async (path, options) => {
                if (path === '/macros') throw new Error('Временная ошибка');
                return window.originalAdminRequest(path, options);
            };
        }""")
        if width < 600:
            page.locator('.ad-bottom [data-av="more"]').click()
            page.locator('#adContent [data-ad="page"][data-av="macros"]').click()
        else:
            page.locator('.ad-rail [data-av="macros"]').click()
        expect(page.locator('#adContent')).to_contain_text('Не удалось загрузить раздел')
        page.evaluate('() => { window.AdminAPI.request = window.originalAdminRequest; }')
        page.locator('#adContent [data-ad="refresh"]').click()
        expect(page.locator('#adContent [data-ad="macroNew"]')).to_be_visible()
        assert not errors
        assert all(status == 200 for _, status in responses), responses
        browser.close()


def test_analytics_counts_only_open_issues(admin_client):
    for title in ['Открытый', 'Закрытый']:
        created = admin_client.post('/api/admin/disputes', json={'title': title, 'text': 'Проверка'})
        assert created.status_code == 200
        if title == 'Закрытый':
            response = admin_client.post('/api/admin/issues/' + created.json()['id'], json={'state': 'Закрыто', 'text': 'Проверено'})
            assert response.status_code == 200, response.text
    assert admin_client.get('/api/admin/analytics').json()['openIssues'] == 1


@pytest.mark.parametrize('stale,expected', [(False, 'ok'), (True, 'unknown')])
def test_system_health_uses_fresh_monitoring(admin_client, monkeypatch, stale, expected):
    from bot import owner_backup_control

    monkeypatch.setattr(owner_backup_control, 'status', lambda: {
        'stale': stale,
        'items': [{'name': 'CRM PostgreSQL', 'status': 'healthy', 'detail': 'Проверено'}],
    })
    data = admin_client.get('/api/admin/health').json()
    database = next(item for item in data['items'] if item['name'] == 'CRM PostgreSQL')
    assert database['status'] == expected
