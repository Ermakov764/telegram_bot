#!/usr/bin/env python3
"""Проверка §6.6: payment_verify → confirm / reject (без Telegram)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bot.storage import MemoryStore  # noqa: E402


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def main() -> None:
    s = MemoryStore()
    s.save = lambda: None  # type: ignore[method-assign]

    cust, mgr = 111, 222
    app = s.create_application(cust)
    app.work_type_name = "Тест"
    app.topic = "Тема"
    s.submit_application(app.id)
    ok, _ = s.claim_application(app.id, mgr)
    _assert(ok, "claim failed")
    app = s.set_quoted(app.id, 3000, payment_requisites="СБП +79990000000")
    _assert(app.price_rub == 3000, "price stored")
    _assert(app and app.status == "awaiting_payment", "awaiting_payment")
    _assert(
        s.application_claimed_by(app.id) == mgr,
        "manager still owns app after quote (sticky claim)",
    )
    _assert(
        s.report_payment(app.id, receipt={}) is None,
        "payment without receipt rejected",
    )
    _assert(not s.has_open_payment_verify(app.id), "no task without receipt")

    receipt = {"file_id": "receipt-1", "kind": "photo", "name": "чек.jpg"}
    app = s.report_payment(app.id, receipt=receipt)
    _assert(app is not None, "report_payment")
    _assert(s.has_open_payment_verify(app.id), "payment_verify open")
    _assert(app.payment_receipt == receipt, "receipt stored")
    _assert(
        s.report_payment(app.id, receipt=receipt) is None,
        "duplicate payment report rejected",
    )
    task = next(
        t
        for t in s.work_tasks.values()
        if t.entity_id == app.id and t.task_type == "payment_verify"
    )
    _assert(task.claimed_by == mgr and task.status == "claimed", "payment_verify claimed")
    ok, tip = s.manager_may_act_on_application(app.id, mgr)
    _assert(ok, f"manager may confirm payment: {tip}")

    app, err = s.confirm_payment(app.id)
    _assert(err is None and app and app.status == "in_progress", "confirm")
    _assert(not s.has_open_payment_verify(app.id), "task closed after confirm")

    app2 = s.create_application(cust)
    app2.work_type_name = "Тест2"
    app2.topic = "Тема2"
    s.submit_application(app2.id)
    s.claim_application(app2.id, mgr)
    app2 = s.set_quoted(app2.id, 1000, payment_requisites="Карта 4111…")
    _assert(app2.payment_reject_note is None, "no reject note on quote")
    receipt2 = {"file_id": "receipt-2", "kind": "file", "name": "чек.pdf"}
    s.report_payment(app2.id, receipt=receipt2)
    app2, err = s.reject_payment(app2.id, manager_id=mgr)
    _assert(err is None and app2 and app2.status == "awaiting_payment", "reject status")
    _assert(not s.has_open_payment_verify(app2.id), "task closed after reject")
    _assert(app2.payment_receipt is None, "rejected receipt cleared")
    _assert(bool(app2.payment_reject_note), "reject note for customer UI")
    inbox = s.customer_inbox.get(cust, [])
    _assert(any("не подтверждена" in (m.get("text") or "").lower() for m in inbox), "customer msg")

    print("OK: payment_verify confirm + reject")


if __name__ == "__main__":
    main()
