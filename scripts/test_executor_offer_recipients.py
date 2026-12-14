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
from store_harness import use_memory_store


async def main():
    with tempfile.TemporaryDirectory() as tmp:
        storage.DATA_DIR = Path(tmp)
        storage.DATA_FILE = Path(tmp) / "store.json"
        st = use_memory_store()
        settings.allow_self_assignment = False
        settings.executor_telegram_ids = "1,2,3,4"
        order = storage.OrderDraft(id="order", application_id="app", customer_telegram_id=1,
                                   manager_telegram_id=2, status="awaiting_executor")
        st.orders[order.id] = order
        st.roles = {1: "customer", 2: "manager", 3: "customer", 4: "executor"}
        st.admin_executor_meta["4"] = {"competence": 5, "rating": 4.8}
        rows = offers.create_offers_for_order(st, order.id)
        # Only an active executor receives a queued row; customer 3 is filtered.
        assert [o["executor_telegram_id"] for o in rows] == [4]
        assert rows[0]["status"] == "pending"

        stale = {"id": "old", "order_id": "order", "executor_telegram_id": 1, "status": "pending"}
        st.executor_offers.append(stale)
        assert not st.pending_offers_for_executor(1)
        assert st.accept_executor_offer("old", executor_id=1)[0] is None

        class Bot:
            def __init__(self): self.recipients = []
            async def send_message(self, user_id, text, **kwargs):
                if "Решение по предложению" in text:
                    self.recipients.append(user_id)

        bot = Bot()
        await offers.notify_pending_offers(bot, rows + [stale])
        assert bot.recipients == [4]

        # A second executor joins the queue but is not offered until the first
        # candidate rejects the order.
        settings.executor_telegram_ids = "1,2,3,4,5"
        st.roles[5] = "executor"
        st.admin_executor_meta["5"] = {"competence": 5, "rating": 4.0}
        await offers.sync_executor_offers(bot, 5)
        assert not st.pending_offers_for_executor(5)
        offer4 = st.pending_offers_for_executor(4)[0]
        st.reject_executor_offer(offer4["id"], executor_id=4)
        promoted = st.pending_offers_for_executor(5)
        assert promoted and promoted[0]["order_id"] == "order"
        await offers.notify_pending_offers(bot, promoted)
        assert bot.recipients[-1] == 5
        assert st.accept_executor_offer(promoted[0]["id"], executor_id=5)[0]
    print("OK: sequential offers respect active role and ranking")


if __name__ == "__main__":
    asyncio.run(main())
