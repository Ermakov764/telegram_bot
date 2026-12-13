#!/usr/bin/env python3
"""Проверка изоляции чата исполнителя и сохранения ожидания оффера."""
import asyncio
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bot import bot_client
import bot.storage as storage
import bot.webapp_api as api
import bot.executor_notify as notify
import bot.menu_kb as menu
from fastapi import HTTPException
from bot.config import settings
from bot.webapp_auth import WebAppUser


async def main():
    with tempfile.TemporaryDirectory() as tmp:
        storage.DATA_DIR = Path(tmp)
        storage.DATA_FILE = Path(tmp) / "store.json"
        settings.executor_telegram_ids = "303"
        settings.manager_telegram_ids = "202"
        st = storage.MemoryStore()
        storage.store = st
        api.store = st
        notify.store = menu.store = st
        order = storage.OrderDraft(id="order-1", application_id="app-1", customer_telegram_id=101,
                                   manager_telegram_id=202, status="awaiting_executor")
        st.orders[order.id] = order
        st.executor_offers.append({"id": "offer-1", "order_id": order.id,
                                   "executor_telegram_id": 303, "status": "pending"})
        st.save()
        st = storage.MemoryStore()
        storage.store = st
        api.store = st
        notify.store = menu.store = st
        st.roles[303] = "executor"
        assert st.orders[order.id].status == "awaiting_executor"
        assert st.executor_offers[0]["status"] == "pending"
        owner = WebAppUser(202, None)
        try:
            api._executor_chat_order(order.id, owner)
            raise AssertionError("chat opened before acceptance")
        except HTTPException as exc:
            assert exc.status_code == 409
        assert st.accept_executor_offer("offer-1", executor_id=404)[0] is None
        assert st.accept_executor_offer("offer-1", executor_id=303)[0]
        try:
            api._executor_chat_order(order.id, WebAppUser(404, None))
            raise AssertionError("other manager has access")
        except HTTPException as exc:
            assert exc.status_code == 403
        incoming = st.add_executor_message(order.id, "executor", 303, "Вопрос", {"file_id": "file", "name": "x.pdf"})
        assert not st.manager_inbox and not st.customer_inbox
        sent = []
        class FakeBot:
            async def send_message(self, user_id, text, **kwargs):
                sent.append((user_id, text))
                return SimpleNamespace(message_id=55)
            async def edit_message_text(self, text, **kwargs):
                sent.append((kwargs["chat_id"], text))
            async def send_document(self, user_id, document, caption):
                sent.append((user_id, caption))
                return SimpleNamespace(document=SimpleNamespace(file_id="upload"))
            async def send_media_group(self, user_id, media):
                sent.append((user_id, "album"))
                return [SimpleNamespace(document=SimpleNamespace(file_id=f"group-{i}"), photo=[], media_group_id="group", message_id=60+i) for i in range(len(media))]
        async def with_bot(fn):
            return await fn(FakeBot())
        bot_client.with_bot = with_bot
        await api.executor_chat_send(order.id, api.SendMessageIn(text="Ответ <тест>", reply_to_msg_id=incoming["id"]), owner)
        assert sent[0][0] == 303 and "&lt;тест&gt;" in sent[0][1]
        class FakeUpload:
            filename = "test.txt"
            content_type = "text/plain"
            async def read(self, size): return b"test"
        await api.executor_chat_upload(order.id, FakeUpload(), "подпись", incoming["id"], owner)
        history = await api.executor_chat_history(order.id, owner)
        messages = [x for x in history["messages"] if x["sender"] != "system"]
        assert [x["text"] for x in messages] == ["Вопрос", "Ответ <тест>", "подпись"]
        assert all(x["reply_to_msg_id"] == incoming["id"] for x in messages[1:])
        assert messages[0]["manager_read"]
        sent_before = len(sent)
        result = await api.executor_chat_upload_group(order.id, [FakeUpload(), FakeUpload()], "группа", "", "test-batch", owner)
        assert result["count"] == 2
        await api.executor_chat_upload_group(order.id, [FakeUpload(), FakeUpload()], "группа", "", "test-batch", owner)
        assert sum(1 for x in sent[sent_before:] if x[1] == "album") == 1
        st = storage.MemoryStore()
        assert len([r for r in st.executor_conversation(order.id) if r['sender'] != 'system']) == 5
        assert not st.manager_inbox and not st.customer_inbox
        st.orders[order.id].status = "closed"
        api.store = st
        try:
            await api.executor_chat_send(order.id, api.SendMessageIn(text="Закрыт"), owner)
            raise AssertionError("sent to closed order")
        except HTTPException as exc:
            assert exc.status_code == 409
    print("OK: executor chat access, persistence, isolation and pending offers")


if __name__ == "__main__":
    asyncio.run(main())
