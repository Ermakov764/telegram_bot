"""Customer draft wizard through handlers with Telegram transport mocked."""

import asyncio
import sys
import tempfile
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aiogram import Bot
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.storage.base import StorageKey
from aiogram.methods import SendMessage, EditMessageText, DeleteMessage
from aiogram.types import Message, CallbackQuery
from bot import (
    storage,
    draft_wizard,
    draft_attachments_step,
    application_attachments,
    reply_menu,
    menu_kb,
)
from bot.handlers import customer
from bot.states import NewApplication
from bot import application_details


class Transport:
    def __init__(self):
        self.sequence = 100
        self.messages = {}
        self.calls = []
        self.bot = Bot("123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijk")
        self.bot.session = AsyncMock(side_effect=self.call)

    def message(self, text=None, *, mid=None, photo=None):
        self.sequence += 1
        return Message(
            message_id=mid or self.sequence,
            date=0,
            chat={"id": 10, "type": "private"},
            from_user={"id": 10, "is_bot": False, "first_name": "Test"},
            text=text,
            photo=photo,
        ).as_(self.bot)

    async def call(self, bot, method, **kwargs):
        self.calls.append(method)
        if isinstance(method, SendMessage):
            message = self.message(method.text)
            self.messages[message.message_id] = method.text
            return message
        if isinstance(method, EditMessageText):
            self.messages[method.message_id] = method.text
            return self.message(method.text, mid=method.message_id)
        if isinstance(method, DeleteMessage):
            self.messages.pop(method.message_id, None)
        return True

    async def callback(self, state, data):
        fields = await state.get_data()
        mid = fields.get("draft_screen_mid", 1)
        return CallbackQuery(
            id=str(self.sequence),
            from_user={"id": 10, "is_bot": False, "first_name": "Test"},
            chat_instance="test",
            data=data,
            message=self.message(self.messages.get(mid), mid=mid),
        ).as_(self.bot)


async def main():
    now = datetime(2026, 12, 13, 10, 30, tzinfo=draft_wizard.MOSCOW)
    for value in ("22.12", "22.12.26", "22.12.2026"):
        assert draft_wizard.parse_date(value, now).isoformat() == "2026-12-22"
    assert draft_wizard.parse_date("завтра", now).isoformat() == "2026-12-14"
    assert draft_wizard.parse_date("02.01", now).isoformat() == "2027-01-02"
    for value in ("31.02.2026", "abc", "22.12.2"):
        try:
            draft_wizard.parse_date(value, now)
        except ValueError:
            pass
        else:
            raise AssertionError(value)
    try:
        draft_wizard.deadline_value("2026-12-14", "09:00", now)
    except ValueError as exc:
        assert "14 декабря 2026" in str(exc)
    else:
        raise AssertionError("short deadline accepted")
    assert draft_wizard.deadline_value("2026-12-14", "15:00", now).startswith(
        "2026-12-14T12:00"
    )

    with tempfile.TemporaryDirectory() as tmp, ExitStack() as patches:
        patches.enter_context(patch.object(storage, "DATA_DIR", Path(tmp)))
        patches.enter_context(
            patch.object(storage, "DATA_FILE", Path(tmp) / "store.json")
        )
        store = storage.MemoryStore()
        store.set_role(10, "customer")
        from bot import customer_apps_list

        for module in (
            customer_apps_list,
            storage,
            customer,
            draft_wizard,
            draft_attachments_step,
            application_attachments,
            reply_menu,
            menu_kb,
        ):
            patches.enter_context(patch.object(module, "store", store))
        patches.enter_context(patch.object(customer, "_track_product"))
        patches.enter_context(patch.object(draft_wizard, "local_now", return_value=now))
        clock = patches.enter_context(
            patch.object(application_details, "datetime", wraps=datetime)
        )
        clock.now.return_value = now
        transport = Transport()
        state = FSMContext(
            MemoryStorage(), StorageKey(bot_id=123456, chat_id=10, user_id=10)
        )

        async def click(data, handler=customer.draft_navigation):
            callback = await transport.callback(state, data)
            await handler(callback, state)

        async def write(text):
            await customer.draft_text_input(transport.message(text), state)

        await customer.new_application(transport.message("Новая заявка"), state)
        app = store.applications[(await state.get_data())["app_id"]]
        mid = (await state.get_data())["draft_screen_mid"]
        await click("wt:coursework", customer.on_work_type)
        await write("Игра")
        await write("Культуроведение")
        keyboard = next(call.reply_markup for call in reversed(transport.calls) if isinstance(call, EditMessageText))
        assert any(button.callback_data.startswith("draft:date:") for row in keyboard.inline_keyboard for button in row)
        await click("draft:calendar:2027-01")
        assert "Выберите дату" in transport.messages[mid]
        await click("draft:date:2026-12-14")
        keyboard = next(call.reply_markup for call in reversed(transport.calls) if isinstance(call, EditMessageText))
        assert not any(button.callback_data.startswith("draft:time:") or button.callback_data == "draft:manual_time" for row in keyboard.inline_keyboard for button in row)
        await write("09:00")
        assert await state.get_state() == NewApplication.deadline_time.state
        assert (await state.get_data())["draft_date"] == "2026-12-14"
        assert "Ближайший" in transport.messages[mid]
        await click("draft:step:customer_deadline")
        await write("22.12.26")
        await write("10:20")
        assert await state.get_state() == NewApplication.deadline_confirm.state
        await click("draft:deadline_done")
        await click("draft:skip")
        assert await state.get_state() == NewApplication.attachments.state
        assert (await state.get_data())["draft_screen_mid"] == mid
        app.draft_attachments = [{"file_id": "photo1", "kind": "photo", "name": "фото"}]
        await state.update_data(draft_pending_albums=["album"])
        await click("app:att:done", customer.on_attachments_done)
        assert await state.get_state() == NewApplication.attachments.state
        await state.update_data(draft_pending_albums=[])
        await click("app:att:done", customer.on_attachments_done)
        assert await state.get_state() == NewApplication.confirm.state
        await click("draft:edit")
        await click("draft:step:topic")
        await write("Новая тема")
        assert await state.get_state() == NewApplication.confirm.state
        assert app.topic == "Новая тема" and len(app.draft_attachments) == 1
        await click("draft:edit")
        await click("draft:step:customer_deadline")
        await write("23.12.2026 15:00")
        await click("draft:deadline_done")
        assert await state.get_state() == NewApplication.confirm.state
        assert app.customer_deadline_at.startswith("2026-12-23T12:00")
        await click("app:att:back", customer.on_attachments_back)
        await click("draft:files")
        await click("draft:remove:0")
        assert not app.draft_attachments
        await click("app:att:done", customer.on_attachments_done)
        assert await state.get_state() == NewApplication.attachments.state
        photo = transport.message(
            photo=[
                {"file_id": "photo2", "file_unique_id": "u2", "width": 10, "height": 10}
            ]
        )
        await customer.on_application_attachment(photo, state)
        assert len(app.draft_attachments) == 1
        assert (await state.get_data())["draft_screen_mid"] != mid
        assert mid not in transport.messages
        await click("app:att:done", customer.on_attachments_done)
        with patch.object(
            customer, "commit_and_forward_draft_files", new_callable=AsyncMock
        ), patch.object(
            customer, "_notify_managers_new_application", new_callable=AsyncMock
        ):
            await click("app:submit", customer.submit_app)
        assert app.status == "awaiting_price" and await state.get_state() is None
        assert not any(
            text in ("\u200b", "\u2007", "Оформляем заявку…")
            for text in transport.messages.values()
        )
        assert not any(
            "Новая заявка ·" in text or "Проверьте заявку" in text
            for text in transport.messages.values()
        )

        # All category-specific steps, back navigation and category change.
        for code in (
            "lab",
            "practice",
            "formatting",
            "article_rinc",
            "thesis_higher",
            "thesis_spo",
            "article_vak1",
            "article_vak2",
            "article_vak3",
        ):
            await customer.new_application(transport.message("Новая заявка"), state)
            app = store.applications[(await state.get_data())["app_id"]]
            await click("wt:" + code, customer.on_work_type)
            await write("Тема работы")
            await write("История")
            await write("22.12")
            await write("21:00")
            await click("draft:deadline_done")
            await click("draft:skip")
            if code in ("lab", "practice"):
                await click("draft:complexity:средняя")
                await write("Тема — История")
            elif code == "formatting":
                await write("20")
            elif code == "article_rinc":
                await click("draft:skip")
            elif code in ("thesis_higher", "thesis_spo"):
                await click("parts:3", customer.on_parts)
                await write("Введение\nАнализ\nВыводы")
            assert await state.get_state() == NewApplication.attachments.state, code
            if code in ("article_vak1", "article_vak2", "article_vak3"):
                callback = await transport.callback(state, "parts:3")
                await state.clear()
                recovery = next(
                    handler for handler in customer.router.callback_query.handlers
                    if handler.callback == customer.recover_draft_callback
                )
                matches, _ = await recovery.check(callback, raw_state=None)
                assert matches
                await customer.recover_draft_callback(callback, state)
                assert (await state.get_data())["app_id"] == app.id
                assert await state.get_state() == NewApplication.attachments.state
                assert app.parts_count == 0
            app.draft_attachments = [{"file_id": str(i)} for i in range(3)]
            await click("app:att:done", customer.on_attachments_done)
            await click("draft:edit")
            await click("draft:step:work_type")
            await click("wt:coursework", customer.on_work_type)
            assert await state.get_state() == NewApplication.confirm.state
            assert not app.work_details and app.parts_count == 0
            await click("app:cancel", customer.cancel_app_draft)
            assert app.id not in store.applications

        # A delayed album must never land in a new draft after cancellation.
        await customer.new_application(transport.message("Новая заявка"), state)
        old_id = (await state.get_data())["app_id"]
        await click("app:cancel", customer.cancel_app_draft)
        await customer.new_application(transport.message("Новая заявка"), state)
        new_app = store.applications[(await state.get_data())["app_id"]]
        await draft_attachments_step.process_attachment_batch(
            [photo], state, expected_app_id=old_id
        )
        assert not new_app.draft_attachments
        await click("app:cancel", customer.cancel_app_draft)
    print(
        "PASS: calendar, flexible dates, deadline limits, all service branches, review edits, attachments, submission and cancellation"
    )


if __name__ == "__main__":
    asyncio.run(main())
