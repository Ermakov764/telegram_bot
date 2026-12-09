from pathlib import Path
from playwright.sync_api import sync_playwright
js=Path('webapp/admin_v1/admin_chat.js').read_text()
with sync_playwright() as p:
 browser=p.chromium.launch(headless=True,args=['--no-sandbox'])
 page=browser.new_page(viewport={'width':390,'height':844})
 page.set_content('<div id="root"></div>')
 page.add_script_tag(content=js)
 page.evaluate('''window.esc=x=>String(x);window.ico=()=>'';window.mname=x=>'Менеджер '+x;window.api={request:async p=>p.endsWith('/threads')?{threads:[{id:'2',count:0},{id:'3',count:0}]}:{messages:[]}}''')
 html=page.evaluate("AdminChat.page(api,esc,()=>'',ico,mname,()=>'<p>Нет сообщений</p>')")
 page.locator('#root').evaluate('(e,h)=>e.innerHTML=h',html)
 page.evaluate("AdminChat.pick(api,esc,ico,mname,'2')")
 assert page.locator('.ad-chat').evaluate("e=>e.classList.contains('ad-thread-open')")
 page.locator('#adChatText').fill('черновик 2')
 page.evaluate("AdminChat.pick(api,esc,ico,mname,'3')")
 assert page.locator('#adChatText').input_value()==''
 page.locator('#adChatText').fill('черновик 3')
 page.evaluate("AdminChat.pick(api,esc,ico,mname,'2')")
 assert page.locator('#adChatText').input_value()=='черновик 2'
 print('PASS: mobile chat navigation and per-thread drafts')
 browser.close()
