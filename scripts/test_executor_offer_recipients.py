#!/usr/bin/env python3
"""Проверка изоляции получателей предложений без Telegram и рабочих данных."""
import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot.storage as storage
import bot.executor_offers as offers
from bot.config import settings


async def main():
    with tempfile.TemporaryDirectory() as tmp:
        storage.DATA_DIR = Path(tmp)
        storage.DATA_FILE = Path(tmp) / "store.json"
        st = storage.MemoryStore()
        offers.store = st
        settings.allow_self_assignment = False
        settings.executor_telegram_ids = "1,2,3,4"
        order = storage.OrderDraft(id="order", application_id="app", customer_telegram_id=1,
                                   manager_telegram_id=2, status="awaiting_executor")
        st.orders[order.id] = order
        st.roles = {1: "customer", 2: "manager", 3: "customer", 4: "executor"}
        rows = offers.create_offers_for_order(st, order.id)
        assert {o["executor_telegram_id"] for o in rows} == {3, 4}
        stale = {"id": "old", "order_id": "order", "executor_telegram_id": 1, "status": "pending"}
        st.executor_offers.append(stale)
        assert not st.pending_offers_for_executor(1)
        assert st.accept_executor_offer("old", executor_id=1)[0] is None
        class Bot:
            def __init__(self): self.recipients = []
            async def send_message(self, user_id, text, **kwargs): self.recipients.append(user_id)
        bot = Bot()
        await offers.notify_pending_offers(bot, rows + [stale])
        assert bot.recipients == [4]
        assert not rows[0].get("notified_at") and rows[1].get("notified_at")
        st.roles[3] = "executor"
        pending = [o for o in st.pending_offers_for_executor(3) if not o.get("notified_at")]
        await offers.notify_pending_offers(bot, pending)
        assert bot.recipients == [4, 3]
        assert st.pending_offers_for_executor(3)[0].get("notified_at")
        assert st.accept_executor_offer(rows[0]["id"], executor_id=3)[0]
        assert not st.pending_offers_for_executor(4)
        later = storage.OrderDraft(id="later", application_id="app2", customer_telegram_id=1,
                                   manager_telegram_id=2, status="awaiting_executor")
        st.orders[later.id] = later
        settings.executor_telegram_ids = "1"
        assert not offers.create_offers_for_order(st, later.id)
        settings.executor_telegram_ids = "1,5"
        st.roles[5] = "executor"
        await offers.sync_executor_offers(bot, 5)
        assert st.pending_offers_for_executor(5)[0]["order_id"] == "later"
        assert bot.recipients[-1] == 5
        offer = st.pending_offers_for_executor(5)[0]
        st.reject_executor_offer(offer["id"], executor_id=5)
        await offers.sync_executor_offers(bot, 5)
        assert not st.pending_offers_for_executor(5)
        settings.allow_self_assignment = True
        settings.executor_telegram_ids = "1"
        st.roles[1] = "customer"
        self_order = storage.OrderDraft(id="self", application_id="own", customer_telegram_id=1,
                                        manager_telegram_id=1, status="awaiting_executor")
        st.orders[self_order.id] = self_order
        self_offer = offers.create_offers_for_order(st, self_order.id)[0]
        await offers.notify_pending_offers(bot, [self_offer])
        assert bot.recipients[-1] == 5
        st.roles[1] = "executor"
        await offers.sync_executor_offers(bot, 1)
        assert bot.recipients[-1] == 1
        assert st.accept_executor_offer(self_offer["id"], executor_id=1)[0]
    print("OK: offers respect customer, manager and active role")


if __name__ == "__main__":
    asyncio.run(main())
