#!/usr/bin/env python3
"""Проверка версий, доступа, сроков и напоминаний без Telegram и реальных данных."""
import asyncio
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot.storage as storage
import bot.webapp_api as api
from bot.order_reminders import due_order_reminders, send_due_reminders
from bot.webapp_auth import WebAppUser
from fastapi import HTTPException


async def main():
    with tempfile.TemporaryDirectory() as tmp:
        storage.DATA_DIR = Path(tmp)
        storage.DATA_FILE = Path(tmp) / "store.json"
        st = storage.MemoryStore()
        api.store = st
        order = storage.OrderDraft(id="order", application_id="app", customer_telegram_id=1,
                                   manager_telegram_id=2, executor_telegram_id=3, status="in_progress")
        st.orders[order.id] = order
        files = [{"file_id": "file1", "name": "one.pdf"}, {"file_id": "file2", "name": "two.pdf"}]
        assert st.submit_executor_work(order.id, 4, files, "")[0] is None
        assert st.submit_executor_work(order.id, 3, [], "")[0] is None
        first, error = st.submit_executor_work(order.id, 3, files, "первая версия")
        assert not error and first["version"] == 1 and order.status == "quality_review"
        assert st.submit_executor_work(order.id, 3, files, "")[0] is None
        assert st.review_executor_work(order.id, 9, "revise", "ошибка")[0] is None
        assert st.review_executor_work(order.id, 2, "revise", "")[0] is None
        assert st.review_executor_work(order.id, 2, "revise", "Исправить введение")[0]
        assert order.status == "revision" and first["status"] == "revision"
        second, _ = st.submit_executor_work(order.id, 3, files, "исправлено")
        assert second["version"] == 2
        assert st.review_executor_work(order.id, 2, "accept", "")[0]
        assert order.status == "quality_accepted" and second["status"] == "accepted"
        assert st.review_executor_work(order.id, 2, "accept", "")[0] is None
        assert st.advance_order(order.id, action="deliver_accepted")[0] is None
        second["customer_delivered_indices"] = [0]
        assert st.advance_order(order.id, action="deliver_accepted")[0]
        assert order.status == "delivered"
        st = storage.MemoryStore()
        assert [x["status"] for x in st.submissions_for_order("order")] == ["revision", "accepted"]
        assert st.orders["order"].status == "delivered"
        api.store = st
        owner = WebAppUser(2, None)
        try:
            await api.set_order_deadline("order", api.OrderDeadlineIn(deadline_at="2027-01-01T10:00"), owner)
            raise AssertionError("naive datetime accepted")
        except HTTPException as e:
            assert e.status_code == 400
        try:
            await api.list_work_submissions("order", WebAppUser(8, None))
            raise AssertionError("unauthorized manager")
        except HTTPException as e:
            assert e.status_code == 403
        order = st.orders["order"]
        order.status = "in_progress"
        now = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)
        order.deadline_at = (now + timedelta(hours=12)).isoformat()
        due = due_order_reminders(st, now)
        assert len(due) == 1 and due[0][1:3] == (3, "deadline_soon")
        class Bot:
            def __init__(self): self.sent = []; self.fail = True
            async def send_message(self, user_id, text, **kwargs):
                if self.fail: raise RuntimeError("network")
                self.sent.append((user_id, text, kwargs))
        bot = Bot()
        await send_due_reminders(bot, st, now)
        assert due_order_reminders(st, now), "failed delivery must be retried"
        bot.fail = False
        await send_due_reminders(bot, st, now)
        assert not due_order_reminders(st, now)
        assert due_order_reminders(st, now + timedelta(hours=13))[0][1:3] == (2, "deadline_overdue")
        order.status = "quality_review"
        st.work_submissions[-1].update(status="review", submitted_at=(now - timedelta(hours=25)).isoformat())
        assert due_order_reminders(st, now)[0][1:3] == (2, "review_wait")
    print("OK: submissions, revisions, deadlines, permissions and reminders")


if __name__ == "__main__":
    asyncio.run(main())
