"""JSON для экрана оплаты заказчика."""

from __future__ import annotations

from typing import Any

from bot.application_status import application_status_key, application_status_label
from bot.config import settings
from bot.quote_backfill import backfill_quote_fields
from bot.payment_receipt_util import receipt_file_entries, receipt_summary_name
from bot.payment_schedule import schedule_summary
from bot.storage import ApplicationDraft, store


def customer_payment_payload(app: ApplicationDraft) -> dict[str, Any]:
    app = store.applications.get(app.id) or app
    if backfill_quote_fields(app, store):
        store.save()
    receipt = app.payment_receipt if isinstance(app.payment_receipt, dict) else None
    pending = store.has_open_payment_verify(app.id)
    order = store.order_for_application(app.id)
    price = app.amount_due()
    requisites = app.customer_requisites()
    can_pay = (
        app.status == "awaiting_payment"
        and not pending
        and price is not None
        and price > 0
        and bool(requisites)
    )
    return {
        "application_id": app.id,
        "id_short": app.customer_number or app.id[:8],
        "topic": app.topic,
        "work_type": app.work_type_name,
        "parts_count": app.parts_count or 0,
        "price_rub": price,
        "total_price_rub": app.price_rub,
        "payment_stages": [
            {key: stage[key] for key in ("description", "amount_rub", "status") if key in stage}
            for stage in app.payment_stages
        ],
        "payment_schedule": schedule_summary(app),
        "schedule_mode": app.schedule_mode,
        "current_stage": app.current_stage,
        "quote_status": app.status,
        "quote_sent_at": app.quote_sent_at,
        "quote_accepted_at": app.quote_accepted_at,
        "can_accept_quote": app.status == "quote_sent",
        "price_rub_quote": app.price_rub,
        "overpayment_rub": sum(
            int(stage.get("overpayment_rub") or 0)
            for stage in (app.payment_schedule or [])
        ),
        "payment_requisites": requisites,
        "payment_comment": app.manager_panel.get("payment_comment", ""),
        "transfer_comment_hint": (
            f"{getattr(order, 'number', '') or app.id[:8]} "
            f"{(app.payment_schedule or app.payment_stages or [{}])[min(app.current_stage, max(0, len(app.payment_schedule or app.payment_stages or [{}]) - 1))].get('payment_code', 'П1')}"
        ),
        "status": app.status,
        "status_display": application_status_key(app),
        "status_label": application_status_label(app),
        "can_pay": can_pay,
        "can_submit": can_pay,
        "payment_pending": pending,
        "payment_rejected": bool(app.payment_reject_note) and not pending,
        "reject_note": app.payment_reject_note,
        "receipt": (
            {
                "name": receipt_summary_name(receipt),
                "kind": receipt.get("kind"),
                "at": receipt.get("at"),
                "count": len(receipt_file_entries(receipt)),
            }
            if receipt
            else None
        ),
        "max_receipt_files": 3,
        "max_file_mb": settings.customer_max_file_mb,
        "quoted_at": app.quoted_at,
    }
