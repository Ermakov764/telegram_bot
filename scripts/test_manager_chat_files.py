#!/usr/bin/env python3
"""Manager chat attachments: no duplicate cards, compact coloured file rows."""

import asyncio
import sys
import tempfile
from pathlib import Path

import httpx
from playwright.async_api import async_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot import storage
from bot.config import settings


def make_owned_app(st, customer_id: int, manager_id: int):
    app = st.create_application(customer_id)
    app.status = "awaiting_price"
    app.topic = "Проверка чеков и вложений"
    st._create_work_task("quote", "application", app.id, priority=10)
    ok, error = st.claim_application(app.id, manager_id)
    assert ok, error
    return app


async def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        settings.crm_database_url = ""
        settings.crm_staff_from_db = False
        settings.webapp_dev_bypass = True
        settings.webapp_production = False
        settings.manager_telegram_ids = "2"
        settings.bot_token = "123456:test"
        storage.DATA_DIR = Path(directory)
        storage.DATA_FILE = Path(directory) / "store.json"
        storage.store = storage.MemoryStore()
        storage.store.roles[2] = "manager"

        from bot.customer_payment_report import push_payment_receipt_inbox
        from bot.webapp_api import app as webapp

        app = make_owned_app(storage.store, 1, 2)
        app.status = "awaiting_payment"
        receipt = {
            "kind": "file",
            "file_id": "telegram-receipt-1",
            "name": "05_Daviy_2023_Dissertation.pdf",
            "size": 1_258_291,
            "at": "2026-12-02T04:10:00+00:00",
        }
        assert storage.store.report_payment(app.id, receipt=receipt)
        # The real Telegram path stores a caption row without name/size. It
        # used to create a second, empty attachment card in the manager chat.
        push_payment_receipt_inbox(app, customer_telegram_id=1, receipt=receipt)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=webapp),
            base_url="http://test",
            headers={"X-Dev-Manager-Id": "2"},
        ) as client:
            snapshot = await client.get(
                "/api/manager/bootstrap", params={"lite": False}
            )
            assert snapshot.status_code == 200, snapshot.text
            body = snapshot.json()
            messages = body["messages"][f"{app.id}|customer"]
            attachment = next(item for item in messages if item.get("fileIds"))
            assert len(attachment["fileIds"]) == 1, attachment
            file_id = attachment["fileIds"][0]
            metadata = body["files"][file_id]
            assert metadata["name"] == receipt["name"], metadata
            assert metadata["size"] == receipt["size"], metadata
            assert metadata.get("contentKey"), metadata

            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(args=["--no-sandbox"])
                page = await browser.new_page(
                    viewport={"width": 390, "height": 844}, color_scheme="dark"
                )
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))

                await page.add_init_script(
                    "if (!crypto.randomUUID) crypto.randomUUID = () => '00000000-0000-4000-8000-' + String(Date.now()).padStart(12, '0');"
                )

                async def route_request(route):
                    request = route.request
                    if not request.url.startswith("http://test/"):
                        await route.fulfill(
                            status=200,
                            body="",
                            content_type="application/javascript",
                        )
                        return
                    response = await client.request(
                        request.method,
                        request.url,
                        content=request.post_data_buffer,
                        headers={
                            "Content-Type": request.headers.get(
                                "content-type", "application/json"
                            )
                        },
                    )
                    await route.fulfill(
                        status=response.status_code,
                        body=response.content,
                        content_type=response.headers.get(
                            "content-type", "text/plain"
                        ),
                    )

                await page.route("**/*", route_request)
                await page.goto("http://test/manager-v2", wait_until="networkidle")
                await page.wait_for_selector('[data-nav="tasks"]', timeout=20000)
                await page.wait_for_function("rows.some(row => row.owner)", timeout=15000)
                await page.evaluate(
                    "async (id) => mergeRequestDetail(await window.ManagerAPI.requestDetail(id))",
                    app.id,
                )
                await page.evaluate(
                    "(id) => { const row = rows.find(item => item.id === id); selected = row.id; tab = 'chat'; renderChat(row); }",
                    app.id,
                )
                await page.wait_for_selector(".chat-thread .chat-file", timeout=10000)
                incoming = await page.evaluate(
                    """() => {
                      const card = document.querySelector('.chat-thread .chat-file');
                      return {
                        count: document.querySelectorAll('.chat-thread .chat-file').length,
                        name: card.querySelector('.chat-file__name').textContent,
                        meta: card.querySelector('.chat-file__meta').textContent,
                        icon: card.querySelector('.chat-file__icon').className,
                        download: !!card.querySelector('[data-download-file]'),
                      };
                    }"""
                )
                assert incoming["count"] == 1, incoming
                assert incoming["name"] == receipt["name"], incoming
                assert "PDF" in incoming["meta"] and "1.2 МБ" in incoming["meta"], incoming
                assert "0 Б" not in incoming["meta"], incoming
                assert "chat-file__icon--pdf" in incoming["icon"], incoming
                assert incoming["download"], incoming

                # A draft with many files stays compact: three visible rows and
                # the rest behind one disclosure.
                composer = await page.evaluate(
                    """() => {
                      const row = rows.find(item => item.owner);
                      if (selected !== row.id || tab !== 'chat') { selected = row.id; tab = 'chat'; renderChat(row); }
                      const files = [
                        new File(['pdf'], 'act.pdf', {type: 'application/pdf'}),
                        new File(['xls'], 'table.xlsx', {type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'}),
                        new File(['doc'], 'report.docx', {type: 'application/msword'}),
                        new File(['zip'], 'archive.zip', {type: 'application/zip'}),
                        new File(['png'], 'screen.png', {type: 'image/png'}),
                      ];
                      const key = chatKey(row, 'customer');
                      attachments[key] = registerFiles(files);
                      renderChat(row);
                      const host = document.querySelector('.chat-compose .chat-files');
                      const details = host.querySelector('.chat-files__more');
                      return {
                        visible: host.querySelectorAll(':scope > .chat-files__list > .chat-file').length,
                        total: host.querySelectorAll('.chat-file').length,
                        summary: details?.querySelector('summary')?.textContent || '',
                        icons: [...host.querySelectorAll('.chat-file__icon')].map(icon => icon.className),
                      };
                    }"""
                )
                assert composer["visible"] == 3, composer
                assert composer["total"] == 5, composer
                assert "2 файла" in composer["summary"], composer
                assert any("--pdf" in item for item in composer["icons"]), composer
                assert any("--sheet" in item for item in composer["icons"]), composer
                assert not errors, errors
                await browser.close()

    print("PASS: manager chat deduplicates receipt files and keeps multi-file drafts compact")


if __name__ == "__main__":
    asyncio.run(main())
