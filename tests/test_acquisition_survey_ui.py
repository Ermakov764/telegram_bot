from pathlib import Path

from playwright.sync_api import sync_playwright


def test_owner_survey_editor_report_and_export():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.set_content('''<div id="ownerBoot"></div><div id="ownerApp" hidden></div>
                            <dialog id="ownerDialog"></dialog><div id="ownerToast" hidden></div>''')
        page.add_style_tag(content=Path("webapp/superuser/owner.css").read_text())
        page.evaluate('''() => {
            window.calls = [];
            window.survey = {question: 'Откуда вы о нас узнали?', options: ['Поиск'], enabled: true};
            window.OwnerAPI = {
                request: async (path, options = {}) => {
                    window.calls.push({path, options});
                    if (path === '/bootstrap') return {owner: {name: 'Владелец'}};
                    if (path === '/api/owner/survey' && options.method === 'PUT') {
                        window.survey = options.body;
                        return options.body;
                    }
                    if (path === '/api/owner/survey') return {
                        survey: window.survey,
                        report: {shown: 1, answered: 1, groups: [], answers: [{
                            user_id: 1, answered_at: '2026-12-17T10:00:00Z', answer: 'Другое',
                            other: '<img src=x onerror="window.injected=true">',
                        }]},
                    };
                    return {};
                },
                download: async (path, filename) => {window.downloaded = {path, filename};},
            };
        }''')
        page.add_script_tag(content=Path("webapp/superuser/owner.js").read_text())
        page.locator('.ow-bottom [data-v="more"]').click()
        page.locator('#owContent [data-v="survey"]').click()
        page.locator('#owSurveyQuestion').fill('Новый вопрос?')
        page.locator('#owSurveyOptions').fill('Поиск\nДрузья')
        page.locator('[data-ow="surveySave"]').click()
        page.wait_for_function("window.survey.question === 'Новый вопрос?'")
        assert page.evaluate('window.survey.options') == ['Поиск', 'Друзья']
        page.locator('[data-ow="surveyExport"]').click()
        assert page.evaluate('window.downloaded.path') == '/api/owner/survey/export'
        assert not page.evaluate('Boolean(window.injected)')
        assert page.locator('#owContent img').count() == 0
        browser.close()
