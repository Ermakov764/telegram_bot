import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.test_manager_responsive_e2e import configure_test_app, _free_port
from playwright.sync_api import sync_playwright
import uvicorn


def browser(port, st, app):
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = b.new_page()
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
        assert not errors, errors
        b.close()
        print(
            "PASS: multi-select persists through polling, reload and deselection in Chromium"
        )


async def main():
    api = configure_test_app()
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
