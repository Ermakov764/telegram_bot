from pathlib import Path
import json
from playwright.sync_api import sync_playwright
root=Path(__file__).resolve().parents[1]
html=(root/'prototype/index.html').read_text()
results=[]
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path='/usr/bin/chromium',args=['--no-sandbox'])
    for w,h in [(320,568),(360,640),(375,667),(390,844),(430,932),(540,720),(844,390),(768,1024),(820,1180),(1024,768),(1180,820),(1280,720),(1920,1080)]:
        page=browser.new_page(viewport={'width':w,'height':h})
        errors=[];page.on('pageerror',lambda e: errors.append(str(e)))
        page.set_content(html)
        for view in ['files','uploads','review','delivery']:
            page.locator(f'button[data-act="nav:{view}"]:visible').first.click()
            overflow=page.evaluate('document.documentElement.scrollWidth-innerWidth')
            results.append({'size':[w,h],'screen':view,'pass':overflow<=0 and not errors,'overflow':overflow,'errors':errors[:]})
        page.locator('button[data-act="nav:files"]:visible').first.click()
        for fid,kind in [(3,'pdf'),(2,'spreadsheet'),(4,'archive'),(10,'quarantine')]:
            page.locator(f'button[data-act="open:{fid}"]:visible').first.click()
            overflow=page.evaluate('document.documentElement.scrollWidth-innerWidth')
            results.append({'size':[w,h],'screen':kind,'pass':overflow<=0 and not errors,'overflow':overflow,'errors':errors[:]})
            page.locator('button[data-act="back"]:visible').first.click()
        page.locator('button[data-act="role"]:visible').first.click()
        for view in ['admin','jobs','policies','audit']:
            page.locator(f'button[data-act="nav:{view}"]:visible').first.click()
            overflow=page.evaluate('document.documentElement.scrollWidth-innerWidth')
            results.append({'size':[w,h],'screen':view,'pass':overflow<=0 and not errors,'overflow':overflow,'errors':errors[:]})
        page.close()
    page=browser.new_page(viewport={'width':390,'height':844});page.set_content(html)
    def click(a):page.locator(f'button[data-act="{a}"]:visible').first.click()
    def shot(n):page.screenshot(path=str(root/'screenshots'/f'{n}.png'),full_page=False)
    shot('01_files_mobile');click('open:3');shot('02_pdf_mobile');click('nextPage');assert '2 / 5' in page.locator('#main').inner_text();click('comment');page.fill('#commentText','Проверить расчёт');click('confirmModal');assert 'Проверить расчёт' in page.locator('#main').inner_text();click('compare');shot('03_compare_mobile');click('back');click('open:2');click('set:sheetName:Лист 2');shot('04_excel_mobile');click('back');click('open:4');click('tree');click('entry');shot('05_archive_mobile');click('closeModal');click('back');click('open:10');assert page.locator('button[data-act="download"]').is_disabled();shot('06_quarantine_mobile');click('back');click('nav:uploads');click('demoUpload');click('offline');assert page.locator('button[data-act="advance:1"]').is_disabled();shot('07_upload_mobile');click('offline');click('advance:1');assert '84%' in page.locator('#main').inner_text();click('role');shot('08_admin_mobile');click('nav:jobs');click('retryJob:0');assert page.locator('button[data-act="retryJob:0"]').is_disabled();shot('09_jobs_mobile');click('nav:policies');shot('10_policy_mobile');results.append({'test':'viewer pages/comment/diff, sheets, archive, quarantine, upload pause/resume, admin retry','pass':True});page.close()
    page=browser.new_page(viewport={'width':1280,'height':850});page.set_content(html);shot('11_files_desktop');click('open:3');shot('12_viewer_desktop');click('role');shot('13_admin_desktop');page.close()
    page=browser.new_page(viewport={'width':390,'height':844});page.set_content(html)
    click('advancedSearch');page.fill('#advancedQ','Отчёт');shot('14_search_mobile');click('confirmModal');assert 'Отчёт.pdf' in page.locator('#main').inner_text();page.fill('#search','');results.append({'test':'advanced search form and name filter','pass':True})
    click('link');shot('15_links_mobile');click('revoke:L-001');click('link');assert 'Отозвана' in page.locator('.dialog').inner_text();click('closeModal');results.append({'test':'link management demo','pass':True})
    click('open:6');click('ocr');shot('16_ocr_mobile');assert 'Не подтверждает' in page.locator('.dialog').inner_text();click('closeModal');click('back');results.append({'test':'OCR warning','pass':True})
    click('open:12');assert page.locator('video').count()==1;click('speed:1.5');assert page.locator('video').evaluate('(v)=>v.playbackRate')==1.5;shot('17_media_mobile');click('back');results.append({'test':'local demo media and playback rate','pass':True})
    click('open:13');shot('18_code_mobile');click('back');click('open:14');click('nextPage');assert 'Глава 2' in page.locator('#main').inner_text();click('back');results.append({'test':'code and ebook demo','pass':True})
    click('open:15');click('rotate');assert page.locator('.viewer').inner_html().find('rotate(90deg)')>=0;click('back');results.append({'test':'image rotation','pass':True})
    click('open:3');click('nextPage');click('back');click('open:3');assert '2 / 5' in page.locator('#main').inner_text();click('approve');click('confirmModal');assert 'Одобрен' in page.locator('#main').inner_text();click('back');page.locator('input[data-pick="3"]').check();click('addManifest');click('nav:delivery');assert 'Отчёт.pdf · v3' in page.locator('#main').inner_text();shot('19_delivery_mobile');click('completeness');shot('20_completeness_mobile');click('closeModal');click('freeze');click('confirmModal');assert 'M-002' in page.locator('#main').inner_text();results.append({'test':'viewer state, approval, manifest and immutable snapshot demo','pass':True})
    click('roles');click('chooseRole:customer');assert 'Заказчик' in page.locator('#main').inner_text();assert 'Чек.jpg' not in page.locator('#main').inner_text();shot('21_customer_mobile');click('roles');click('chooseRole:executor');assert 'Исполнитель' in page.locator('#main').inner_text();assert 'Чек.jpg' not in page.locator('#main').inner_text();shot('22_executor_mobile');results.append({'test':'scoped role screen mockups','pass':True});click('roles');click('chooseRole:manager');click('theme');shot('23_files_mobile_light');page.close()
    page=browser.new_page(viewport={'width':768,'height':1024});page.set_content(html);shot('24_files_tablet');click('open:3');shot('25_viewer_tablet');page.close()
    browser.close()
(root/'tests/results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2));print(f'{sum(r["pass"] for r in results)}/{len(results)} passed');assert all(r['pass'] for r in results)
