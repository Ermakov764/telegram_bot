from pathlib import Path
from playwright.sync_api import sync_playwright
js=Path('webapp/admin_v1/admin_preview.js').read_text()
with sync_playwright() as p:
 browser=p.chromium.launch(headless=True,args=['--no-sandbox'])
 page=browser.new_page(viewport={'width':390,'height':844})
 page.set_content('''<dialog id="adFilePreview"><h2 id="adFilePreviewTitle"></h2><small id="adFilePreviewMeta"></small><button id="adFileCompare"></button><button id="adFilePreviewToggle"></button><a id="adFilePreviewDownload"></a><div id="adFilePreviewBody"></div></dialog>''')
 page.add_script_tag(content=js)
 page.evaluate('''window.testApi={request:async (path,options={})=>{if(path.includes('/download'))return new Blob(['spreadsheet']); if(path.endsWith('/preview'))return {kind:'xlsx',paged:true,sheets:[{sheet_id:'0',name:'Лист А'},{sheet_id:'1',name:'Лист Б'}]};if(path.includes('/cells'))return {cells:[{row:0,col:0,value:path.includes('/1/')?'Второй':'Первый'}],total_rows:1};throw Error(path)}}''')
 page.evaluate("AdminPreview.open(testApi,'file','table.xlsx')")
 page.wait_for_selector('.ad-sheet-grid table')
 assert page.locator('.ad-sheet-grid').inner_text()=='Первый'
 page.get_by_text('Лист Б').click()
 page.wait_for_function("document.querySelector('.ad-sheet-grid').innerText.includes('Второй')")
 assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
 print('PASS: admin XLSX sheet selection, 390px')
 browser.close()
