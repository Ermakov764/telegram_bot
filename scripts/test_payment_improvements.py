#!/usr/bin/env python3
"""Проверка доработок оплаты: backfill, статус payment_verification."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bot.application_status import application_status_key, application_status_label
from bot.quote_backfill import backfill_quote_fields
from bot.storage import MemoryStore  # noqa: E402


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def main() -> None:
    s = MemoryStore()
    s.save = lambda: None  # type: ignore[method-assign]

    cust, mgr = 111, 222
    app = s.create_application(cust)
    app.topic = "Тема backfill"
    s.submit_application(app.id)
    s.claim_application(app.id, mgr)
    app.status = "awaiting_payment"
    quote_text = (
        "Согласована цена: 4500 ₽.\n"
        "Реквизиты:\nСБП 7999\n"
        "Оплата — экран."
    )
    s.log_manager_out(
        app.id,
        quote_text,
        customer_telegram_id=cust,
        manager_telegram_id=mgr,
        kind="quote",
    )
    _assert(backfill_quote_fields(app, s), "backfill changed")
    _assert(app.price_rub == 4500, "price backfill")
    _assert("7999" in app.payment_requisites, "requisites backfill")

    app2 = s.create_application(cust)
    app2.topic = "Verify"
    s.submit_application(app2.id)
    s.set_quoted(app2.id, 2000, payment_requisites="Карта")
    s.report_payment(
        app2.id,
        receipt={"file_id": "x", "kind": "photo", "name": "c.jpg", "at": "t"},
    )
    _assert(
        application_status_key(app2, s) == "payment_verification",
        "status key",
    )
    _assert(
        "проверк" in application_status_label(app2, s),
        "status label RU",
    )

    app3 = s.create_application(cust)
    s.submit_application(app3.id)
    s.set_quoted(app3.id, 1000, payment_requisites="СБП")
    s.report_payment(
        app3.id,
        receipt={"file_id": "y", "kind": "file", "name": "c.pdf", "at": "t"},
    )
    updated, err = s.reject_payment(app3.id, manager_id=mgr, note="Сумма не совпала")
    app3 = updated or app3
    _assert(err is None, f"reject: {err}")
    _assert(app3.payment_reject_note, "reject note stored")
    _assert(app3.payment_receipt is None, "receipt cleared on reject")
    from services.crm.modules.finance.payments import repeat_payment_thread_line

    repeat = repeat_payment_thread_line(app3, reject_note=app3.payment_reject_note or "")
    _assert(repeat and "Повторная форма" in repeat, "repeat payment line")
    _assert("1000" in repeat, "repeat price in line")

    from bot.payment_receipt_util import make_receipt_bundle, receipt_file_entries

    bundle = make_receipt_bundle(
        [
            {"file_id": "a", "kind": "file", "name": "a.pdf", "size": 10, "at": "t"},
            {"file_id": "b", "kind": "photo", "name": "b.jpg", "size": 20, "at": "t"},
        ]
    )
    _assert(len(receipt_file_entries(bundle)) == 2, "bundle files")
    app4 = s.create_application(cust)
    s.submit_application(app4.id)
    s.set_quoted(app4.id, 500, payment_requisites="СБП")
    s.report_payment(app4.id, receipt=bundle)
    _assert(s.has_open_payment_verify(app4.id), "bundle verify task")

    print("OK: payment improvements")


if __name__ == "__main__":
    main()