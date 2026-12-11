#!/usr/bin/env python3
"""Непрочитанные предложения и сообщения исполнителя без сети Telegram."""
import asyncio
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot.storage as storage
import bot.menu_kb as menu
import bot.executor_notify as notify
import bot.handlers.executor as executor
from bot.config import settings

async def main():
    with tempfile.TemporaryDirectory() as tmp:
        storage.DATA_DIR = Path(tmp)
        storage.DATA_FILE = Path(tmp) / "store.json"
        settings.executor_telegram_ids = "3"
        settings.manager_telegram_ids = "2"
        st = storage.MemoryStore()
        storage.store = st
        menu.store = notify.store = executor.store = st
        order = storage.OrderDraft(id="order", application_id="app", customer_telegram_id=1,
                                   manager_telegram_id=2, executor_telegram_id=3, status="in_progress")
        other = storage.OrderDraft(id="other", application_id="otherapp", customer_telegram_id=1,
                                   manager_telegram_id=2, executor_telegram_id=3, status="in_progress")
        pending = storage.OrderDraft(id="pending", application_id="papp", customer_telegram_id=1,
                                     manager_telegram_id=2, status="awaiting_executor")
        st.orders = {o.id:o for o in (order, other, pending)}
        st.roles[3] = "manager"
        st.executor_offers.append({"id":"offer", "order_id":"pending", "executor_telegram_id":3, "status":"pending"})
        first = st.add_executor_message("order", "manager", 2, "Важное уточнение")
        second = st.add_executor_message("other", "manager", 2, "Другой заказ")
        class Bot:
            def __init__(self): self.sent=[]; self.edited=[]
            async def send_message(self, user_id, text, **kwargs):
                self.sent.append((user_id, text, kwargs))
                return SimpleNamespace(message_id=len(self.sent))
            async def edit_message_text(self, text, **kwargs): self.edited.append((text, kwargs))
            async def delete_message(self, *args): pass
        bot=Bot()
        await notify.notify_executor_messages(bot, 3)
        assert not bot.sent and not first["executor_notified"]
        st.roles[3] = "executor"
        kb=menu.main_menu_for_user(3).keyboard
        assert "🔴 Предложения (1)" == kb[0][0].text
        assert "🔴 Мои заказы (2)" == kb[0][1].text
        await notify.notify_executor_messages(bot, 3)
        assert sum("Новое сообщение от менеджера" in x[1] for x in bot.sent) == 2
        assert all(x["executor_notified"] for x in (first, second))
        count=len(bot.sent)
        await notify.notify_executor_messages(bot, 3)
        assert len(bot.sent)==count
        third = st.add_executor_message("order", "manager", 2, "Ещё вопрос")
        await notify.notify_executor_messages(bot, 3)
        assert len(bot.edited) == 1 and "2 новых" in bot.edited[0][0]
        class ReplyMessage:
            from_user = SimpleNamespace(id=3)
            reply_to_message = SimpleNamespace(message_id=order.executor_notice_message_id)
            message_id = 700
            text = "Ответ исполнителя"
            caption = None
            document = None
            photo = None
            async def answer(self, *args, **kwargs): pass
        reply_message = ReplyMessage(); reply_message.bot = bot
        class ReplyState:
            async def get_data(self): return {"executor_order_id": "order"}
        await executor.executor_chat_message(reply_message, ReplyState())
        assert st.executor_conversation("order")[-1]["reply_to_msg_id"] == third["id"]
        st.mark_executor_offers_seen(3, {"offer"})
        assert menu.main_menu_for_user(3).keyboard[0][0].text == "Предложения"
        class State:
            async def set_state(self, value): pass
            async def update_data(self, **kwargs): pass
        class Msg:
            def __init__(self): self.sent=[]
            async def answer(self, text, **kwargs): self.sent.append(text)
        class Callback:
            from_user=SimpleNamespace(id=3)
            data="exec:chat:order"
            message=Msg()
            async def answer(self, *args, **kwargs): pass
        cb=Callback(); cb.bot=bot
        await executor.open_executor_chat(cb, State())
        assert any("Важное уточнение" in x for x in cb.message.sent)
        assert first["executor_read"] and third["executor_read"] and not second["executor_read"]
        assert menu.main_menu_for_user(3).keyboard[0][1].text == "🔴 Мои заказы (1)"
        st = storage.MemoryStore()
        assert st.executor_unread_messages(3)[0]["order_id"] == "other"
    print("OK: executor alerts, badges, role switch and per-order read")

if __name__ == "__main__":
    asyncio.run(main())
