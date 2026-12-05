#!/usr/bin/env python3
"""Уведомление менеджера и сохранение факта принятия исполнителем."""
import asyncio
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot.storage as storage
import bot.handlers.executor as executor
import bot.webapp_api as api
from bot.webapp_auth import WebAppUser
from fastapi import HTTPException

async def main():
    with tempfile.TemporaryDirectory() as tmp:
        storage.DATA_DIR = Path(tmp)
        storage.DATA_FILE = Path(tmp) / "store.json"
        st = storage.MemoryStore()
        order = storage.OrderDraft(id="order", application_id="app", customer_telegram_id=1,
                                   manager_telegram_id=2, status="awaiting_executor")
        st.orders[order.id] = order
        offer = {"id":"offer", "order_id":"order", "executor_telegram_id":3, "status":"pending"}
        st.executor_offers.append(offer)
        st.roles[3] = "executor"
        executor.store = st
        executor.find_offer = lambda _: offer
        notified = []
        class Bot:
            async def send_message(self, user_id, text): notified.append((user_id, text))
        async def materials(*args, **kwargs): pass
        executor.deliver_materials_to_executor = materials
        class Callback:
            from_user = SimpleNamespace(id=3)
            data = "exec:offer:ok:offer"
            bot = Bot()
            message = None
            async def answer(self, *args, **kwargs): pass
        await executor.offer_callback(Callback())
        assert order.status == "in_progress" and order.executor_accepted_at
        assert not order.executor_acceptance_seen and notified[0][0] == 2
        st = storage.MemoryStore()
        assert not st.orders["order"].executor_acceptance_seen
        api.store = st
        try:
            await api.acknowledge_executor_acceptance("order", WebAppUser(99, None))
            raise AssertionError("unauthorized acknowledgement")
        except HTTPException as e:
            assert e.status_code == 403
        await api.acknowledge_executor_acceptance("order", WebAppUser(2, None))
        st = storage.MemoryStore()
        assert st.orders["order"].executor_acceptance_seen
        st.orders["order"].executor_accepted_at = None
        st.save()
        st = storage.MemoryStore()
        assert st.orders["order"].executor_accepted_at and not st.orders["order"].executor_acceptance_seen
    print("OK: executor acceptance notification, acknowledgement and migration")

if __name__ == "__main__":
    asyncio.run(main())
