"""Offline visual/reference smoke tests; no production API or Telegram client."""
from pathlib import Path
import os, json
from playwright.sync_api import sync_playwright
root=Path(__file__).resolve().parents[1]; html=(root/'prototype/index.html').read_text(); results=[]
with sync_playwright() as p:
 b=p.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH','/usr/bin/chromium'),args=['--no-sandbox','--disable-dev-shm-usage'],headless=True)
 for w,h in [(320,568),(360,640),(375,667),(390,844),(430,932),(540,720),(844,390),(768,1024),(820,1180),(1024,768),(1180,820),(1280,720),(1920,1080)]:
  page=b.new_page(viewport={'width':w,'height':h},color_scheme='dark',device_scale_factor=1,has_touch=w<1280,is_mobile=w<768); page.set_default_timeout(2500);errors=[];page.on('pageerror',lambda e: errors.append(str(e)))
  try:
   page.goto('about:blank');page.set_content(html); widths=[]
   for section in ['apps','orders','finance','tasks']:
    page.locator(f'[data-nav="{section}"]').click(timeout=2500); widths.append(page.evaluate('document.documentElement.scrollWidth-innerWidth'))
    if section in ['apps','orders'] and w<1280: assert page.locator('#ux29Status').is_visible()
   assert max(widths)<=1, widths
   assert not errors,errors
   if w in [390,768,1280]:
    page.locator('[data-nav="orders"]').click();page.screenshot(path=str(root/f'screenshots/06_orders_{w}_dark.png'))
    if w==768:
     page.locator('[data-row="О-083"]').first.click(timeout=2000);page.screenshot(path=str(root/'screenshots/07_tablet_detail_768.png'))
   results.append({'case':f'{w}x{h} navigation and width','result':'PASS','overflow_px':max(widths)})
  except Exception as e: results.append({'case':f'{w}x{h}','result':'FAIL','detail':str(e)[:800],'errors':errors})
  print(results[-1],flush=True);page.close()
 page=b.new_page(viewport={'width':390,'height':844},color_scheme='light',has_touch=True,is_mobile=True);page.set_default_timeout(2500);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
 def check(name,fn):
  try: fn();results.append({'case':name,'result':'PASS'})
  except Exception as e: results.append({'case':name,'result':'FAIL','detail':str(e)[:1000]})
  print(results[-1],flush=True)
 def load():page.goto('about:blank');page.set_content(html);page.locator('[data-nav="orders"]').click(timeout=2000);page.locator('#ux29Status').select_option('work');page.locator('[data-row="О-090"]').first.click(timeout=2000)
 def chat():
  load();page.locator('[data-open-chat="customer"]').first.click(timeout=2000);page.locator('#message').fill('Черновик');page.screenshot(path=str(root/'screenshots/08_chat_390_light.png'));page.locator('#ux29Macros').click(timeout=2000);page.screenshot(path=str(root/'screenshots/09_macros_390_light.png'));page.locator('#ux29MacroNew').click();page.locator('#ux29MName').fill('Уточнение');page.locator('#ux29MText').fill('Проверка {order}');page.screenshot(path=str(root/'screenshots/10_macro_editor_390_light.png'));page.locator('#ux29MSave').click();page.locator('[data-ux29-macro="u1"]').click();assert 'Проверка О-090' in page.locator('#message').input_value();assert 'Черновик' in page.locator('#message').input_value()
 check('Mobile chat: draft + create and insert macro',chat)
 def wizard():
  page.goto('about:blank');page.set_content(html);page.locator('[data-nav="apps"]').click();page.locator('#ux29Status').select_option('quote');page.locator('[data-next-row="З-110"]').click();title=page.locator('#orderTitle').input_value();page.locator('#ux29Next').click();page.locator('#ux29Next').click();page.locator('[data-mat-quote]').click();page.locator('dialog[open] [data-preview-file]').first.click();page.wait_for_timeout(250);assert page.locator('#filePreview').evaluate('(e)=>e.open');page.locator('#ux29ZoomIn').click(timeout=2000);assert page.locator('#ux29ZoomLabel').inner_text()=='125%';page.locator('#filePreview').evaluate('(e)=>e.close()');assert page.locator('#materials222').evaluate('(e)=>e.open');page.locator('#materials222').evaluate('(e)=>e.close()');assert page.locator('#modal').evaluate('(e)=>e.open');assert page.locator('#orderTitle').input_value()==title
 check('Wizard → materials → real text preview → zoom → restore form',wizard)
 def verify():
  page.goto('about:blank');page.set_content(html);page.locator('[data-nav="apps"]').click();page.locator('#ux29Status').select_option('verify');page.locator('[data-next-row="З-104"]').click();page.screenshot(path=str(root/'screenshots/11_verify_390_light.png'));assert page.locator('#modal').evaluate('(e)=>e.open');assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
 check('Payment verification dialog opens on phone',verify)
 def review():
  page.goto('about:blank');page.set_content(html);page.locator('[data-nav="orders"]').click();page.locator('#ux29Status').select_option('review');page.locator('[data-next-row="О-083"]').click();page.screenshot(path=str(root/'screenshots/12_review_390_light.png'));assert page.locator('dialog[open]').count()>0
 check('Review results opens on phone',review)
 results.append({'case':'Uncaught JS errors in detailed checks','result':'PASS' if not errors else 'FAIL','detail':errors}); b.close()
(root/'tests/results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2));print(json.dumps(results,ensure_ascii=False,indent=2))
