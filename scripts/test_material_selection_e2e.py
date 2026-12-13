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
        assert page.locator("[data-quote-upload]").is_visible()
        assert not page.locator("#orderFiles").is_visible()
        assert page.locator("#matQuoteSelected .file").count() == 1
        assert "Дополнительные материалы" not in page.locator("#fields").inner_text()
        with page.expect_file_chooser() as chooser:
            page.locator("[data-quote-upload]").click()
        chooser.value.set_files({"name": "manager-notes.txt", "mimeType": "text/plain", "buffer": b"instructions"})
        page.wait_for_function("document.getElementById('quoteUploadStatus').textContent.includes('Загружено файлов')")
        assert page.locator("#matQuoteSelected .file").count() == 2, page.evaluate("({html:$('matQuoteSelected').innerHTML, material:quoteRow.materialSpace})")
        assert "manager-notes.txt" in page.locator("#matQuoteSelected").inner_text()
        assert sum(x.get("selected", False) for x in app.manager_panel["materials"].values()) == 2
        page.locator("[data-mat-quote]").click()
        assert page.locator("[data-mat-select]:checked").count() == 2
        selected_id = page.locator("[data-mat-select]:checked").first.get_attribute("data-mat-select")
        page.locator(f'[data-mat-select="{selected_id}"]').uncheck()
        page.wait_for_function("pendingMaterialSelections.size === 0")
        page.locator("[data-mat-close]").last.click()
        assert page.locator("#matQuoteSelected .file").count() == 1
        page.evaluate("document.getElementById('modal').close()")
        page.reload()
        page.wait_for_function('typeof serverConnected !== "undefined" && serverConnected')
        page.evaluate("(id) => ensureManagerRowHydrated(id).then(() => { selected = id; showModal(); })", app.id)
        assert page.locator("#matQuoteSelected .file").count() == 1
        assert "manager-notes.txt" in page.locator("#matQuoteSelected").inner_text()
        page.locator("#matQuoteSelected").scroll_into_view_if_needed()
        page.wait_for_timeout(400)
        page.screenshot(path="/tmp/manager-selected-materials.png")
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
