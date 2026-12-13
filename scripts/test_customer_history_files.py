"""History downloads stay within the customer's application and navigation replaces old screens."""

import asyncio
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot import storage, customer_dialogue, customer_history_view, reply_menu
from bot.handlers import customer


async def main():
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as patches:
        patches.enter_context(patch.object(storage, "DATA_DIR", Path(tmp)))
        patches.enter_context(
            patch.object(storage, "DATA_FILE", Path(tmp) / "store.json")
        )
        store = storage.MemoryStore()
        for module in (
            storage,
            customer_dialogue,
            customer_history_view,
            reply_menu,
            customer,
        ):
            patches.enter_context(patch.object(module, "store", store))
        store.roles[10] = store.roles[11] = "customer"
        app = store.create_application(10)
        store.manager_inbox.append(
            {
                "type": "message",
                "application_id": app.id,
                "file_id": "photo",
                "content_kind": "photo",
                "text": "Прикреплен файл 📎 фото.jpg",
            }
        )
        buttons = customer_dialogue.customer_history_kb(app.id, 0, 1)
        button = next(
            b
            for row in buttons.inline_keyboard
            for b in row
            if b.callback_data.startswith("cust:file:")
        )
        assert len(button.callback_data.encode()) <= 64
        assert "📎" not in customer_dialogue.history_page_text(app.id, 0)[0]
        bot = SimpleNamespace(
            send_photo=AsyncMock(),
            send_document=AsyncMock(),
            delete_message=AsyncMock(),
        )
        callback = SimpleNamespace(
            data=button.callback_data,
            from_user=SimpleNamespace(id=11),
            answer=AsyncMock(),
            bot=bot,
            message=SimpleNamespace(answer=AsyncMock()),
        )
        await customer.customer_history_file(callback)
        bot.send_photo.assert_not_awaited()
        callback.from_user.id = 10
        await customer.customer_history_file(callback)
        bot.send_photo.assert_awaited_once_with(10, "photo")
        store.set_customer_apps_list_mid(10, 90)
        target = SimpleNamespace(
            bot=bot,
            chat=SimpleNamespace(id=10),
            answer=AsyncMock(return_value=SimpleNamespace(message_id=91)),
        )
        await customer_history_view.send_or_edit_history(target, app.id, 0)
        bot.delete_message.assert_awaited_once_with(chat_id=10, message_id=90)
        assert store.get_customer_apps_list_mid(10) == 91
    print(
        "PASS: history attachment buttons, ownership, photo opening and old navigation cleanup"
    )


asyncio.run(main())
