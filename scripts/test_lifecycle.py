#!/usr/bin/env python3
"""Отмена с возвратом, таймеры заявок, зависшие офферы, срок по умолчанию."""
import asyncio
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot.storage as storage
from bot.config import settings
from bot import lifecycle
from store_harness import use_memory_store

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


def iso(delta: timedelta) -> str:
    return (NOW + delta).isoformat()


class FakeBot:
    def __init__(self):
        self.sent: list[tuple[int, str, object]] = []

    async def send_message(self, uid, text, reply_markup=None):
        self.sent.append((uid, text, reply_markup))

    def to(self, uid):
        return [t for u, t, _ in self.sent if u == uid]


def make_paid_order(st, oid="o1", status="in_progress", executor=3):
    app = storage.ApplicationDraft(
        id="a" + oid, customer_telegram_id=1, work_type_name="Курсовая",
        status="in_progress", price_rub=5000,
    )
    st.applications[app.id] = app
    order = storage.OrderDraft(
        id=oid * 8, application_id=app.id, customer_telegram_id=1,
        manager_telegram_id=2, executor_telegram_id=executor,
        work_type_name="Курсовая", status=status,
    )
    st.orders[order.id] = order
    return app, order


async def test_cancel_and_refund(st):
    bot = FakeBot()
    app, order = make_paid_order(st)
    assert st.request_order_cancel(order.id, 99, "не нужно больше")[0] is None
    assert st.request_order_cancel(order.id, 1, "да")[0] is None
    assert st.request_order_cancel(order.id, 1, "передумал, не нужно")[1] is None
    assert st.request_order_cancel(order.id, 1, "ещё раз")[0] is None  # уже есть запрос

    await lifecycle.run_lifecycle_tick(bot, st, NOW)
    assert len(bot.to(2)) == 1 and "просит отменить" in bot.to(2)[0]
    await lifecycle.run_lifecycle_tick(bot, st, NOW)
    assert len(bot.to(2)) == 1, "уведомление менеджеру не должно дублироваться"

    assert st.decline_cancel_request(order.id, 5)[0] is None  # чужой менеджер
    assert st.decline_cancel_request(order.id, 2, "работа почти готова")[1] is None
    await lifecycle.run_lifecycle_tick(bot, st, NOW)
    assert any("отклонён" in t for t in bot.to(1))
    assert order.status == "in_progress"

    # повторный запрос после отказа разрешён, менеджер одобряет
    assert st.request_order_cancel(order.id, 1, "всё-таки отмените")[1] is None
    _, err = st.cancel_paid_order(order.id, 5, reason="x" * 5)
    assert err, "чужой менеджер не может отменять"
    assert st.cancel_paid_order(order.id, 2, reason="")[0] is None
    done, err = st.cancel_paid_order(order.id, 2, reason="по запросу заказчика")
    assert not err and done.status == "refund_pending"
    assert done.refund["amount_rub"] == 5000
    assert done.cancel_request["status"] == "approved"
    assert order not in st.executor_orders(3)
    assert any(t.task_type == "refund" and t.status == "claimed" for t in st.work_tasks.values())
    assert st.cancel_paid_order(order.id, 2, reason="ещё раз")[0] is None

    bot2 = FakeBot()
    await lifecycle.run_lifecycle_tick(bot2, st, NOW)
    assert any("Возврат оплаты: 5000" in t for t in bot2.to(1))
    assert any("отменён" in t for t in bot2.to(3))
    assert any("Верните оплату" in t for t in bot2.to(2))
    await lifecycle.run_lifecycle_tick(bot2, st, NOW)
    assert len(bot2.to(1)) == 1 and len(bot2.to(2)) == 1 and len(bot2.to(3)) == 1

    assert st.complete_refund(order.id, 5)[0] is None
    final, err = st.complete_refund(order.id, 2, "перевод по СБП")
    assert not err and final.status == "cancelled" and app.status == "cancelled"
    bot3 = FakeBot()
    await lifecycle.run_lifecycle_tick(bot3, st, NOW)
    assert any("возвращена" in t for t in bot3.to(1))
    await lifecycle.run_lifecycle_tick(bot3, st, NOW)
    assert len(bot3.to(1)) == 1
    assert st.complete_refund(order.id, 2)[0] is None


async def test_cancel_not_allowed_after_delivery(st):
    _, order = make_paid_order(st, oid="d", status="delivered")
    assert st.request_order_cancel(order.id, 1, "хочу отменить")[0] is None
    assert st.cancel_paid_order(order.id, 2, reason="нельзя")[0] is None


async def test_failed_delivery_retries(st):
    class Down(FakeBot):
        async def send_message(self, *a, **k):
            raise RuntimeError("telegram down")

    _, order = make_paid_order(st, oid="f")
    st.request_order_cancel(order.id, 1, "не нужно больше")
    await lifecycle.run_lifecycle_tick(Down(), st, NOW)
    assert not order.cancel_request["manager_notified"]
    bot = FakeBot()
    await lifecycle.run_lifecycle_tick(bot, st, NOW)
    assert order.cancel_request["manager_notified"] and bot.to(2)


async def test_unpaid_applications(st):
    bot = FakeBot()
    def mk(aid, age, **kw):
        a = storage.ApplicationDraft(
            id=aid, customer_telegram_id=10, work_type_name="Лаба",
            status="awaiting_payment", price_rub=700,
            created_at=iso(-age), quoted_at=iso(-age), **kw,
        )
        st.applications[aid] = a
        return a
    fresh = mk("fresh", timedelta(hours=2))
    day = mk("day", timedelta(hours=30))
    three = mk("three", timedelta(days=4))
    old = mk("old", timedelta(days=8))
    verifying = mk("verifying", timedelta(days=8))
    st.upsert_payment_verify_task("verifying")

    await lifecycle.run_lifecycle_tick(bot, st, NOW)
    assert old.status == "cancelled" and verifying.status == "awaiting_payment"
    assert fresh.status == day.status == three.status == "awaiting_payment"
    assert not fresh.reminder_flags
    assert "pay_24h" in day.reminder_flags and "pay_72h" in three.reminder_flags
    n = len(bot.sent)
    await lifecycle.run_lifecycle_tick(bot, st, NOW)
    assert len(bot.sent) == n, "напоминания не должны повторяться"

    # активность (сообщение заказчика) сдвигает таймер
    st.customer_inbox.setdefault(10, []).append({"application_id": "day", "at": iso(timedelta(0))})
    assert lifecycle.application_last_activity(st, day) == NOW


async def test_quote_nudge_and_stuck_offers(st):
    bot = FakeBot()
    waiting = storage.ApplicationDraft(
        id="q1", customer_telegram_id=11, work_type_name="Диплом",
        status="awaiting_price", created_at=iso(-timedelta(hours=5)),
    )
    st.applications[waiting.id] = waiting
    settings.manager_telegram_ids = "2"
    settings.executor_telegram_ids = "7,8"

    order = storage.OrderDraft(
        id="stuck" * 2, application_id="x", customer_telegram_id=1,
        manager_telegram_id=2, status="awaiting_executor",
        work_type_name="Статья", created_at=iso(-timedelta(hours=3)),
    )
    st.orders[order.id] = order
    created = storage.__dict__  # noqa
    from bot.executor_offers import create_offers_for_order
    offers = create_offers_for_order(st, order.id)
    assert len(offers) == 2
    for o in offers:
        o["created_at"] = iso(-timedelta(hours=7))
        o["expires_at"] = iso(-timedelta(hours=6))

    await lifecycle.run_lifecycle_tick(bot, st, NOW)
    assert sum(o["status"] == "expired" for o in offers) == 1
    assert sum(o["status"] == "pending" for o in offers) == 1
    assert any("ждёт цену" in t for t in bot.to(2))
    assert any("не ответил" in t or "отказались" in t for t in bot.to(2))
    n = len(bot.sent)
    await lifecycle.run_lifecycle_tick(bot, st, NOW)
    assert len(bot.sent) == n, "алерт по зависшим офферам не дублируется"

    assert st.resend_offers(order.id, 5)[0] == []
    fresh, err = st.resend_offers(order.id, 2)
    assert not err and len(fresh) == 2
    assert all(o["status"] == "archived" for o in offers)
    assert sum(o["status"] == "pending" for o in fresh) == 1
    assert sum(o["status"] == "queued" for o in fresh) == 1
    # отказ всех → снова алерт (другая версия состояния)
    for o in fresh:
        o["status"] = "rejected"
    await lifecycle.run_lifecycle_tick(bot, st, NOW)
    assert len(bot.sent) == n + 1
    settings.executor_telegram_ids = ""


async def test_default_deadline(st):
    settings.executor_telegram_ids = ""
    def build(aid, deadline):
        a = storage.ApplicationDraft(
            id=aid, customer_telegram_id=1, work_type_name="Лаба",
            status="awaiting_payment", customer_deadline_at=deadline, price_rub=100,
        )
        st.applications[aid] = a
        return st._create_order_from_application(a, manager_id=2, save=False)

    far = datetime.now(timezone.utc) + timedelta(days=5)
    o = build("dl1", far.isoformat())
    assert datetime.fromisoformat(o.deadline_at) == far - timedelta(days=1)
    near = datetime.now(timezone.utc) + timedelta(hours=20)
    o = build("dl2", near.isoformat())
    assert datetime.fromisoformat(o.deadline_at) == near
    assert build("dl3", "2026-12-30T10:00:00").deadline_at is None  # без часового пояса
    assert build("dl4", None).deadline_at is None
    assert build("dl5", "мусор").deadline_at is None


async def test_review_ending_reminder(st):
    bot = FakeBot()
    order = storage.OrderDraft(
        id="rev" * 3, application_id="r", customer_telegram_id=1,
        manager_telegram_id=2, status="delivered", work_type_name="Лаба",
        review_deadline_at=iso(timedelta(hours=10)), review_notice_pending=False,
    )
    st.orders[order.id] = order
    await lifecycle.run_lifecycle_tick(bot, st, NOW)
    assert any("заканчивается" in t for t in bot.to(1))
    n = len(bot.sent)
    await lifecycle.run_lifecycle_tick(bot, st, NOW)
    assert len(bot.sent) == n


async def main():
    settings.developer_telegram_ids = ""
    settings.crm_staff_from_db = False
    with tempfile.TemporaryDirectory() as tmp:
        storage.DATA_DIR = Path(tmp)
        storage.DATA_FILE = Path(tmp) / "store.json"
        for fn in (
            test_cancel_and_refund,
            test_cancel_not_allowed_after_delivery,
            test_failed_delivery_retries,
            test_unpaid_applications,
            test_quote_nudge_and_stuck_offers,
            test_default_deadline,
            test_review_ending_reminder,
        ):
            st = use_memory_store()
            await fn(st)
            print("ok", fn.__name__)
        assert storage.DATA_FILE.exists()
        assert not storage.DATA_FILE.with_suffix(".json.tmp").exists(), "tmp-файл остался"
        reloaded = storage.MemoryStore()
        assert reloaded.orders or reloaded.applications
    print("OK: lifecycle")


if __name__ == "__main__":
    asyncio.run(main())
