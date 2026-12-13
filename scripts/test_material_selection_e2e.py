import asyncio
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.test_manager_responsive_e2e import configure_test_app, _free_port
from playwright.sync_api import sync_playwright
import uvicorn


def browser(port, st, app):
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = b.new_page(color_scheme="dark")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(f"http://127.0.0.1:{port}/?dev_manager_id=2")
        page.wait_for_function(
            'typeof serverConnected !== "undefined" && serverConnected'
        )
        page.evaluate(
            "(id)=>ensureManagerRowHydrated(id).then(row=>openMaterials(row))", app.id
        )
        page.locator("[data-mat-select]").nth(0).check()
        page.locator("[data-mat-select]").nth(1).check()
        page.wait_for_function(
            'typeof pendingMaterialSelections !== "undefined" && pendingMaterialSelections.size === 0'
        )
        page.wait_for_timeout(4500)
        assert not errors, errors
        assert page.locator("[data-mat-select]:checked").count() == 2
        assert (
            sum(
                x.get("selected", False)
                for x in app.manager_panel.get("materials", {}).values()
            )
            == 2
        )
        page.reload()
        page.wait_for_function(
            'typeof serverConnected !== "undefined" && serverConnected'
        )
        page.evaluate(
            "(id)=>ensureManagerRowHydrated(id).then(row=>openMaterials(row))", app.id
        )
        assert page.locator("[data-mat-select]:checked").count() == 2
        page.locator("[data-mat-select]").nth(0).uncheck()
        page.wait_for_function("pendingMaterialSelections.size === 0")
        assert page.locator("[data-mat-select]:checked").count() == 1
        unchecked = page.locator("[data-mat-select]:not(:checked)").first
        assert unchecked.evaluate("e => getComputedStyle(e).borderTopWidth") == "2px"
        assert unchecked.evaluate("e => getComputedStyle(e).borderTopStyle") == "solid"
        page.evaluate("materialDialog.close()")
        page.evaluate("(id) => { selected = id; showModal(); }", app.id)
        assert page.locator("[data-quote-upload]").count() == 0
        assert page.locator("#matQuoteSelected .file").count() == 1
        page.locator("[data-mat-quote]").click()
        page.locator(".mat-upload summary").click()
        page.locator("#matUpload").set_input_files({"name": "manager-notes.txt", "mimeType": "text/plain", "buffer": b"instructions"})
        page.locator("[data-mat-upload]").click()
        page.wait_for_function("matState(matRow).items.some(item => fileRegistry.get(item.id)?.name === 'manager-notes.txt')")
        uploaded_id = page.evaluate("matState(matRow).items.find(item => fileRegistry.get(item.id)?.name === 'manager-notes.txt').id")
        page.locator(f'[data-mat-select="{uploaded_id}"]').check()
        page.wait_for_function("pendingMaterialSelections.size === 0")
        page.locator("[data-mat-close]").last.click()
        assert page.locator("#matQuoteSelected .file").count() == 2
        page.locator(f'[data-quote-remove="{uploaded_id}"]').click()
        page.wait_for_function("pendingMaterialSelections.size === 0")
        assert page.locator("#matQuoteSelected .file").count() == 1
        assert uploaded_id in app.manager_panel["materials"]
        assert not app.manager_panel["materials"][uploaded_id]["selected"]
        # File names use the existing preview action.
        assert page.locator("#matQuoteSelected [data-preview-file]").count() == 1
        page.evaluate("document.querySelector('[data-quote-section=payment]')?.click()")
        page.locator("[data-payment-mode=stages]").evaluate("e => e.click()")
        assert page.locator("#paymentMode").input_value() == "stages"
        assert page.locator("[data-payment-mode=stages]").get_attribute("aria-pressed") == "true"
        page.evaluate("""() => {
            $('price').value = '10000';
            $('fee').disabled = false;
            $('fee').value = '6000';
            $('stageSplit').click();
        }""")
        totals = page.evaluate("readStagePlan().reduce((s, x) => [s[0] + Number(x.price), s[1] + Number(x.fee)], [0,0])")
        assert totals == [10000, 6000], totals
        assert page.locator("#stageBudget").text_content().count("Распределено полностью") == 2, (page.locator("#stageBudget").text_content(), errors)
        page.evaluate("""() => {
            const editors = document.querySelectorAll('[data-stage-editor]');
            editors[0].querySelector('[data-stage-field=price]').value = '2000';
            editors[0].querySelector('[data-stage-field=fee]').value = '1000';
            editors[1].querySelector('[data-stage-field=price]').value = '3000';
            editors[1].querySelector('[data-stage-field=fee]').value = '2000';
            editors[2].querySelector('[data-stage-remainder]').click();
        }""")
        last = page.evaluate("readStagePlan()[2]")
        assert last['price'] == '5000' and last['fee'] == '3000', last
        page.evaluate("""() => {
            document.querySelector('[data-stage-field=price]').value = '4000';
            validateStagePlan();
        }""")
        assert "Превышение на" in page.locator("#stageBudget").text_content()
        assert page.locator('[data-stage-budget-price]').first.text_content()
        assert page.locator("#confirm").is_disabled()
        page.evaluate("$('price').value = '12000'; validateStagePlan();")
        assert "Превышение на" not in page.locator("#stageBudget").text_content()
        assert page.evaluate("readStagePlan()[0].price") == '4000'
        page.evaluate("$('price').value = '15000'; updateMargin();")
        page.once("dialog", lambda dialog: dialog.dismiss())
        page.locator('[data-budget-mode=stages]').evaluate("e => e.click()")
        assert page.locator('#budgetMode').input_value() == 'fixed'
        page.once("dialog", lambda dialog: dialog.accept())
        page.locator('[data-budget-mode=stages]').evaluate("e => e.click()")
        assert page.locator('#price').input_value() == '12000'
        assert page.locator('#price').evaluate('e => e.readOnly')
        page.evaluate("document.querySelector('[data-stage-field=price]').value = '5000'; updateMargin();")
        assert page.locator('#price').input_value() == '13000'
        assert page.locator('#stageSplit').evaluate('e => e.hidden')
        page.locator('[data-budget-mode=fixed]').evaluate('e => e.click()')
        assert page.locator('#price').input_value() == '13000'
        assert not page.locator('#price').evaluate('e => e.readOnly')
        page.locator('[data-budget-mode=stages]').evaluate('e => e.click()')
        page.wait_for_function("document.getElementById('quoteDraftState').textContent.includes('Сохранено на сервере')")
        assert app.manager_panel['quote_draft']['values']['budgetMode'] == 'stages'
        page.evaluate("""() => {
            $('customerDeadline').value = '2028-03-20T18:00';
            $('executorDeadline').value = '2028-03-18T12:00';
            updateMargin();
        }""")
        last = page.evaluate('readStagePlan().at(-1)')
        assert last['clientDue'] == '2028-03-20T18:00'
        assert last['execDue'] == '2028-03-18T12:00'
        assert page.locator('[data-stage-field=clientDue]').last.evaluate('e => e.readOnly')
        page.locator('#stageSpreadDates').evaluate('e => e.click()')
        plan = page.evaluate('readStagePlan()')
        assert all(plan[i]['clientDue'] < plan[i + 1]['clientDue'] for i in range(len(plan) - 1))
        assert all(stage['execDue'] <= stage['clientDue'] for stage in plan)
        assert page.locator('[data-stage-validation]').count() > 0
        assert 'Укажите, что получит заказчик' in page.locator('#stageError').text_content()
        page.evaluate("document.querySelector('[data-quote-block=stages]').open = true")
        page.locator("#stageBudget").scroll_into_view_if_needed()
        page.wait_for_timeout(300)
        page.screenshot(path="/tmp/manager-stage-budget.png")
        page.reload()
        page.wait_for_function('typeof serverConnected !== "undefined" && serverConnected')
        page.evaluate("(id) => ensureManagerRowHydrated(id).then(() => { selected = id; showModal(); })", app.id)
        assert page.locator("#matQuoteSelected .file").count() == 1
        assert page.locator("#budgetMode").input_value() == "stages"
        assert page.locator("#price").input_value() == "13000"
        assert page.locator("#price").evaluate("e => e.readOnly")
        assert not errors, errors
        b.close()
        print(
            "PASS: selection, manager upload, selected list and persistence after reload in Chromium"
        )


async def main():
    api = configure_test_app()
    import bot.webapp_api as webapp_api
    fake_message = SimpleNamespace(message_id=7, document=SimpleNamespace(file_id="manager-upload"), delete=AsyncMock())
    bot = SimpleNamespace(send_document=AsyncMock(return_value=fake_message), delete_message=AsyncMock())
    async def with_bot(operation):
        return await operation(bot)
    webapp_api._with_bot = with_bot
    from bot import storage

    st = storage.store
    app = st.create_application(1)
    app.topic = "Test"
    app.work_type_name = "Курсовая"
    app.draft_attachments = [
        {"file_id": f"test{i}", "name": f"test{i}.txt", "kind": "file"}
        for i in range(3)
    ]
    st.submit_application(app.id)
    st.claim_application(app.id, 2)
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(api, host="127.0.0.1", port=port, log_level="error")
    )
    task = asyncio.create_task(server.serve())
    await asyncio.sleep(0.5)
    try:
        await asyncio.to_thread(browser, port, st, app)
    finally:
        server.should_exit = True
        await task


asyncio.run(main())
