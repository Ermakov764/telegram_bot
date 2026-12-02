"""JSON для экрана оплаты заказчика."""

from __future__ import annotations

import re
from typing import Any

from bot.config import settings
from bot.storage import ApplicationDraft, store


def _backfill_quote_from_thread(app: ApplicationDraft) -> None:
    """Старые заявки: цена/реквизиты только в переписке."""
    changed = False
    if not app.price_rub or not (app.payment_requisites or "").strip():
        for row in reversed(store.client_messages_for_app(app.id)):
            if row.get("kind") != "quote":
                continue
            text = (row.get("text") or "").strip()
            if not text:
                continue
            if not app.price_rub:
                m = re.search(r"(\d[\d\s]*)\s*₽", text)
                if m:
                    digits = m.group(1).replace(" ", "")
                    if digits.isdigit():
                        app.price_rub = int(digits)
                        changed = True
            if not (app.payment_requisites or "").strip() and "Реквизиты:" in text:
                tail = text.split("Реквизиты:", 1)[-1]
                tail = tail.split("Оплата", 1)[0].strip()
                if tail:
                    app.payment_requisites = tail[:2000]
                    changed = True
            break
    if changed:
        store.save()


def customer_payment_payload(app: ApplicationDraft) -> dict[str, Any]:
    app = store.applications.get(app.id) or app
    _backfill_quote_from_thread(app)
    receipt = app.payment_receipt if isinstance(app.payment_receipt, dict) else None
    pending = store.has_open_payment_verify(app.id)
    price = app.price_rub
    requisites = (app.payment_requisites or "").strip()
    can_pay = (
        app.status == "awaiting_payment"
        and not pending
        and price is not None
        and price > 0
        and bool(requisites)
    )
    return {
        "application_id": app.id,
        "id_short": app.id[:8],
        "topic": app.topic,
        "work_type": app.work_type_name,
        "parts_count": app.parts_count or 0,
        "price_rub": price,
        "payment_requisites": requisites,
        "transfer_comment_hint": f"#{app.id[:8]}",
        "status": app.status,
        "can_pay": can_pay,
        "can_submit": can_pay,
        "payment_pending": pending,
        "payment_rejected": bool(app.payment_reject_note) and not pending,
        "reject_note": app.payment_reject_note,
        "receipt": (
            {
                "name": receipt.get("name"),
                "kind": receipt.get("kind"),
                "at": receipt.get("at"),
            }
            if receipt
            else None
        ),
        "max_file_mb": settings.customer_max_file_mb,
        "quoted_at": app.quoted_at,
    }