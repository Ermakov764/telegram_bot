from pathlib import Path
from playwright.sync_api import sync_playwright


def test_backup_buttons_and_restore_confirmation():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=['--no-sandbox'])
        page = browser.new_page(viewport={'width': 1200, 'height': 900})
        page.set_content('<div id="ownerBoot"></div><div id="ownerApp" class="ow-app" hidden></div><dialog id="ownerDialog"></dialog><div id="ownerToast" hidden></div>')
        page.add_style_tag(content=Path('webapp/superuser/owner.css').read_text())
        page.evaluate('''() => {
          window.calls=[];
          window.OwnerAPI={request:async(path,options={})=>{
            window.calls.push({path,options});
            if(path==='/bootstrap')return {owner:{name:'Владелец'}};
            if(path==='/system/backups')return {backups:[{id:'20261224T000000Z'}],jobs:[],standby:{manual_hold:true}};
            if(path==='/system/health')return {items:[],overall:'unknown'};
            return {};
          }};
        }''')
        page.add_script_tag(content=Path('webapp/superuser/owner.js').read_text())
        page.locator('.ow-side [data-v="system"]').click()
        page.locator('[data-ow="backupNew"]').click()
        page.wait_for_function("window.calls.some(x=>x.path==='/system/backups'&&x.options.method==='POST')")
        page.locator('[data-ow="backupRestore"]').click()
        page.locator('#backupConfirmation').fill('ВОССТАНОВИТЬ РЕЗЕРВ')
        page.locator('[data-ow="backupRestoreConfirm"]').click()
        page.wait_for_function("window.calls.some(x=>x.path.endsWith('/restore')&&x.options.body.confirmation==='ВОССТАНОВИТЬ РЕЗЕРВ')")
        assert page.locator('[data-ow="backupUpload"]').count() == 1
        assert page.locator('[data-ow="backupResume"]').count() == 1
        browser.close()
