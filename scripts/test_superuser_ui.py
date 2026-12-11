"""Owner Mini App renders every section and performs real UI actions at 390/1440px."""

from __future__ import annotations

import re
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OWNER = ROOT / "webapp" / "superuser_v1"


def mock_api() -> str:
    return r"""
() => {
  const metric = (id, label, value, unit='count', quality='complete', drilldown=null) => ({
    metric_id:id,label,value,unit,quality,quality_text:null,definition:'',drilldown_ref:drilldown,
    numerator:null,denominator:null,sample_size:null,as_of:new Date().toISOString(),
  });
  window.ownerCalls=[];
  const report={id:'report-1',name:'Проверка',format:'pdf',state:'ready',progress:100,bytes:1024,sha256:'a',
    requested_at:new Date().toISOString(),expires_at:new Date(Date.now()+86400000).toISOString(),
    params:{from:'2026-12-01',to:'2027-01-01',timezone:'Europe/Moscow',sections:['summary'],format:'pdf'}};
  const reportBlob=new Blob(['%PDF-1.4\\n%%EOF'],{type:'application/pdf'});
  const campaign={id:'campaign-1',code:'abc',name:'VK',platform:'VK',channel:'story',state:'active',version:1,
    starts_on:'2026-12-01',ends_on:'',budget_kopecks:100000,description:'',direct_url:'https://t.me/TestBot?start=abc',
    links:[{id:'link-1',label:'story',mode:'redirect',state:'active',valid_until:null,url:'https://example/r/abc'}]};
  window.OwnerAPI={request:async (path, options={})=>{
    window.ownerCalls.push({path,options});
    const method=options.method||'GET';
    if(path==='/bootstrap') return {owner:{id:'500',name:'Владелец'},botUsername:'TestBot',sections:[],platforms:['Telegram','VK','Другое'],
      timezone:'Europe/Moscow',settingsVersion:0,counts:{},dataFrom:'2026-12-01',asOf:new Date().toISOString(),metricVersion:'1.0',
      reportSections:{summary:'Сводка',finance:'Финансы',marketing:'Маркетинг',methodology:'Методика'}};
    if(path.startsWith('/overview')) return {
      metrics:[metric('submitted','Отправлено заявок',12),metric('paid','Оплачено',5),metric('receipts','Поступления',120000,'rub'),metric('active','Активные заказы',3)],
      finance:{metrics:[metric('receipts','Поступления',120000,'rub'),metric('cashflow','Денежный поток',90000,'rub')],quality:{note:'ok'}},
      obligations:{totals:{incoming_rub:50000,outgoing_rub:20000,no_date:1,conditional:1},rows:[{id:'o1',type_label:'Выплата',source:'Заказ',outstanding_kopecks:2000000,due_at:null}]},
      signals:[{type:'finance',title:'Проверка оплат',text:'1 чек',action:'finance'},{type:'late',title:'Просрочка',text:'1 заказ',action:'operations'}],counts:{alerts:2},as_of:new Date().toISOString()};
    if(path.startsWith('/analytics/sales')) return {metrics:[metric('submitted','Отправлено',12)],funnel:[{id:'submitted',label:'Отправлено',value:12},{id:'paid',label:'Оплачено',value:5}],daily:[],pending:1,quality:{mode:'cohort'}};
    if(path.startsWith('/analytics/marketing')) return {metrics:[metric('spend','Расход',2500,'rub')],funnel:[{id:'tracked',label:'Переходы',value:2}],rows:[{id:'campaign-1',name:'VK',platform:'VK',state:'active',impressions:50000,platform_clicks:1500,tracked_clicks:2,unique_starts:1,submitted:1,paid_orders:1,spend_rub:2500,gross_roas:720}],campaigns:[campaign],quality:{complete:true}};
    if(path.startsWith('/analytics/product')) return {tabs:[],funnel:[{id:'started',label:'Начали',value:2}],buttons:[],paths:[],errors:[],time:{samples:0},devices:[],feedback:{prompted:0,answered:0,csat:null},versions:[],quality:{event_count:2,complete:true,note:'ok'}};
    if(path.startsWith('/analytics/categories')) return {metrics:[metric('categories','Категорий',2)],rows:[{category:'IT',applications:2,paid_orders:1,conversion:50,receipts_rub:1000,margin_rub:300,margin_percent:30}]};
    if(path.startsWith('/analytics/team')) return {metrics:[metric('team','Команда',1)],rows:[{id:'777',name:'Менеджер',applications:2,paid_orders:1,completed:1,conversion:50,receipts_rub:1000,active_now:1,transfers_in:0,transfers_out:0}]};
    if(path.startsWith('/analytics/repeat')) return {metrics:[metric('repeat','Повторные',1)],quality:{note:'ok'}};
    if(path.startsWith('/analytics/seasonality')) return {metrics:[metric('days','Дней',1)],rows:[{date:'2026-12-01',applications:2,paid_orders:1,completed:1,receipts_rub:1000}]};
    if(path.startsWith('/analytics/drilldown')) return {rows:[{id:'a1',displayId:'A1',title:'Заявка',category:'IT',status:'closed',managerId:'777',amountRub:1000,paidAt:null}]};
    if(path.startsWith('/finance/summary')) return {metrics:[metric('receipts','Поступления',1000,'rub')],quality:{note:'ok'}};
    if(path.startsWith('/finance/operations')) return {operations:[{id:'op1',type:'customer_receipt',type_label:'Поступление',actual_at:new Date().toISOString(),title:'Заявка',reference:'a1',amount_rub:1000,quality:'complete'}]};
    if(path.startsWith('/finance/obligations')) return {rows:[{id:'manager:acc1',type:'manager_payable',type_label:'Выплата менеджеру',source:'Начисление',amount_kopecks:1400000,paid_kopecks:0,outstanding_kopecks:1400000,due_at:null,condition:'due',manager_id:777}],totals:{}};
    if(path.startsWith('/finance/managers')) return {rows:[{id:777,name:'Менеджер',accrued_rub:14000,paid_rub:0,outstanding_rub:14000,period_accrued_rub:14000,period_paid_rub:0}]};
    if(path==='/finance/expenses') return {rows:[]};
    if(path==='/api/owner/invitations') return {invitations:[{id:'inv1',name:'Иван',role:'manager',state:'claimed',claimed_id:'900',expires_at:new Date().toISOString()}]};
    if(path==='/api/owner/staff') return {staff:[{telegram_id:777,role:'manager',state:'active',version:1,active_work:1,issued_by:500}]};
    if(path==='/api/owner/staff/audit') return {events:[{action:'grant',role:'manager',subject_id:777,occurred_at:new Date().toISOString(),actor_id:500,reason:'test'}]};
    if(path==='/messages') return {messages:[{id:'m1',sender:'administrator',text:'Проверьте',time:new Date().toISOString(),row:'',read:false}],unread:1,managers:[{id:777,name:'Менеджер'}]};
    if(path.startsWith('/api/superuser/reports/') && options.blob) return reportBlob;
    if(path==='/reports') return {reports:[report]};
    if(path==='/report-templates') return {templates:[]};
    if(path==='/audit') return {events:[{event_id:'e1',kind:'owner',occurred_at:new Date().toISOString(),action:'test',entity_type:'system',entity_id:'x',actor_id:500,result:'success'}]};
    if(path==='/system/health') return {items:[{name:'Backend',status:'healthy',detail:'ok',measured_at:new Date().toISOString()},{name:'File Service',status:'unknown',detail:'Файловый сервис отключён в настройках (UFS_ENABLED=0)',measured_at:new Date().toISOString()}],overall:'healthy',as_of:new Date().toISOString()};
    if(path==='/system/backups') return {backups:[{id:'b1',created_at:new Date().toISOString(),bytes:1024,verify_state:'passed'}]};
    if(path.startsWith('/system/ufs/')) throw Object.assign(new Error('UFS недоступен'),{status:503});
    if(path==='/settings') return {values:{timezone:'Europe/Moscow',observation_days:30,notifications_enabled:false},labels:{timezone:'Часовой пояс',observation_days:'Окно наблюдения',notifications_enabled:'Сигналы'},version:0,audit:[]};
    if(path==='/campaigns' && method==='POST') return {campaign};
    if(path.startsWith('/campaigns/') && method==='PATCH') return {campaign};
    if(path==='/campaigns') return {campaigns:[campaign],platforms:['VK']};
    if(path==='/finance/manager-accruals' && method==='POST') return {accrual:{id:'acc1'}};
    if(path==='/reports' && method==='POST') return {report};
    if(path.startsWith('/settings/') && method==='PATCH') return {version:1};
    throw Object.assign(new Error('unmocked '+path),{status:404});
  },download:async(path,name)=>{window.ownerCalls.push({path:'download',name});return {blob:reportBlob,filename:name,size:reportBlob.size};},
    saveBlob:(blob,name)=>{window.ownerCalls.push({path:'saveBlob',name,size:blob.size});}};
}
"""


def main() -> None:
    script = (OWNER / "owner.js").read_text(encoding="utf-8")
    css = (OWNER / "owner.css").read_text(encoding="utf-8")
    actions = set(re.findall(r'data-ow="([a-zA-Z0-9_]+)"', script))
    handled = set(re.findall(r'action === "([a-zA-Z0-9_]+)"', script))
    assert actions and not (actions - handled), sorted(actions - handled)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        for width, height in ((1440, 900), (390, 844)):
            page = browser.new_page(viewport={"width": width, "height": height})
            page.set_content(
                '<div id="ownerBoot"></div><div id="ownerApp" class="ow-app" hidden></div>'
                '<dialog id="ownerDialog" class="ow-dialog"></dialog><div id="ownerToast" class="ow-toast" hidden></div>'
            )
            page.add_style_tag(content=css)
            page.evaluate(mock_api())
            page.add_script_tag(content=script)
            page.get_by_text("Обзор бизнеса").wait_for()
            assert page.locator("[data-ow='nav']").count() >= 9
            assert page.locator(".ow-side [data-ow='nav']").count() == 10
            sidebar = page.locator(".ow-side").text_content() or ""
            assert "class=" not in sidebar and "data-ow=" not in sidebar, sidebar
            assert ".ow-navbtn" not in sidebar
            assert page.locator('.ow-signal a[href="/admin"]').count() == 1
            page.wait_for_function(
                "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
            )

            def navigate(route):
                if width > 860:
                    page.locator(f'.ow-side [data-ow="nav"][data-v="{route}"]').click()
                elif route in {"overview", "analytics", "finance", "staff"}:
                    page.locator(f'.ow-bottom [data-ow="nav"][data-v="{route}"]').click()
                else:
                    page.locator('.ow-bottom [data-ow="nav"][data-v="more"]').click()
                    page.locator(f'#owContent [data-ow="nav"][data-v="{route}"]').click()

            navigate("analytics")
            page.get_by_text("Когортная воронка").wait_for()
            page.locator('[data-ow="analyticsTab"][data-v="marketing"]').click()
            page.get_by_text("Воронка рекламы").wait_for()
            page.locator('[data-ow="campaignOpen"][data-v="campaign-1"]').click()
            page.locator('[data-ow="campaignNewEdit"]').click()
            page.locator("#owCampaignName").fill("VK updated")
            page.locator('[data-ow="campaignSave"]').click()
            page.wait_for_function(
                "window.ownerCalls.some(c => c.path === '/campaigns/campaign-1' && c.options.method === 'PATCH')"
            )
            page.locator('[data-ow="campaignNew"]').click()
            page.locator("#owCampaignName").fill("Новая кампания")
            page.locator('[data-ow="campaignSave"]').click()
            page.wait_for_function(
                "window.ownerCalls.some(c => c.path === '/campaigns' && c.options.method === 'POST')"
            )

            page.locator('[data-ow="analyticsTab"][data-v="product"]').click()
            page.get_by_text("Ошибки действий").wait_for()
            page.locator('[data-ow="productTab"][data-v="errors"]').click()
            page.get_by_text("Ошибок не зафиксировано").wait_for()
            analytics = page.evaluate(
                """() => {
                  const grid = document.querySelector('#owContent .ow-grid');
                  const tabs = document.querySelector('#owContent .ow-subtabs');
                  const notes = [...document.querySelectorAll('#owContent > p.ow-muted')]
                    .map((node) => node.textContent.trim());
                  return {
                    gap: tabs.getBoundingClientRect().top - grid.getBoundingClientRect().bottom,
                    tabsFit: tabs.scrollWidth <= tabs.clientWidth + 1,
                    tabs: tabs.querySelectorAll('.ow-tab').length,
                    notes,
                  };
                }"""
            )
            assert analytics["gap"] >= 12, analytics
            assert analytics["tabsFit"], analytics
            assert analytics["tabs"] == 8, analytics
            assert analytics["notes"] == ["ok"], analytics

            navigate("finance")
            page.get_by_text("Расчётные листы менеджеров").wait_for()
            page.locator('[data-ow="accrualNew"]').click()
            page.locator("#owAccrualAmount").fill("1000")
            page.locator("#owAccrualReason").fill("Тест")
            page.locator('[data-ow="accrualSave"]').click()
            page.wait_for_function(
                "window.ownerCalls.some(c => c.path === '/finance/manager-accruals' && c.options.method === 'POST')"
            )

            navigate("staff")
            page.get_by_text("Гранты и роли").wait_for()
            navigate("messages")
            page.get_by_role("heading", name="Диалог").wait_for()
            page.locator("#owMessageText").fill("Сообщение")
            page.locator('[data-ow="messageSend"]').click()
            page.wait_for_function(
                "window.ownerCalls.some(c => c.path === '/messages' && c.options.method === 'POST')"
            )

            navigate("reports")
            page.get_by_text("История отчётов").wait_for()
            page.locator('[data-ow="reportNew"]').click()
            select_style = page.eval_on_selector(
                "#owReportMode",
                """el => { const s = getComputedStyle(el); return {
                  appearance: s.appearance, backgroundImage: s.backgroundImage,
                  color: s.color, backgroundColor: s.backgroundColor,
                }; }""",
            )
            assert select_style["appearance"] == "none", select_style
            assert select_style["backgroundImage"] != "none", select_style
            assert select_style["color"] != select_style["backgroundColor"], select_style
            page.locator("#owReportName").fill("Тестовый отчёт")
            page.locator('[data-ow="reportSave"]').click()
            page.wait_for_function(
                "window.ownerCalls.some(c => c.path === '/reports' && c.options.method === 'POST')"
            )
            page.get_by_text("История отчётов").wait_for()
            page.locator('[data-ow="reportDownload"][data-v="report-1"]').click()
            page.get_by_role("heading", name="Отчёт скачан").wait_for()
            assert page.get_by_text("Проверка.pdf").count() >= 1
            assert page.locator(".ow-report-frame").count() == 1
            page.locator('[data-ow="reportSaveAgain"]').click()
            page.wait_for_function(
                "window.ownerCalls.some(c => c.path === 'saveBlob' && c.name === 'Проверка.pdf')"
            )
            page.locator('#ownerDialog [data-ow="closeDlg"]').last.click()

            navigate("audit")
            page.get_by_text("Журнал действий").wait_for()
            navigate("system")
            page.get_by_role("heading", name="Health").wait_for()
            page.get_by_text("Файловый сервис отключён").first.wait_for()
            navigate("settings")
            page.get_by_role("heading", name="История настроек").wait_for()
            page.locator('[data-ow="settingEdit"]').first.click()
            page.locator("#owSettingReason").fill("Тест")
            page.locator('[data-ow="settingSave"]').click()
            page.wait_for_function(
                "window.ownerCalls.some(c => c.path.startsWith('/settings/') && c.options.method === 'PATCH')"
            )

            navigate("help")
            page.get_by_role("heading", name="Инструкция").wait_for()
            page.get_by_text("Что означает «н/д»").wait_for()

            page.locator('[data-ow="theme"]').first.click()
            theme = page.evaluate("document.documentElement.dataset.theme")
            assert theme in {"dark", "light"}
            assert page.evaluate("getComputedStyle(document.documentElement).colorScheme") == theme
            page.wait_for_function(
                "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
            )
            page.close()
        browser.close()
    print("PASS: superuser UI at 390px and 1440px, navigation, dialogs and mutations")


if __name__ == "__main__":
    main()
