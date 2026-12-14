"""Historical cash receipts, including partial payments and overpayments."""
from decimal import Decimal


def kopecks(value):
    return int(Decimal(str(value or 0)) * 100)


def receipt_facts(app):
    rows = []
    schedule = app.payment_schedule or app.payment_stages
    for index, stage in enumerate(schedule):
        history = stage.get("confirmed_history") or []
        for occurrence, payment in enumerate(history):
            rows.append(_receipt(app, f"{index}:payment:{occurrence}", index,
                                 kopecks(payment.get("amount_rub")), payment.get("at"),
                                 payment.get("manager_id")))
        confirmed = stage.get("confirmed_amount_rub")
        if confirmed is None:
            confirmed = stage.get("amount_rub") if stage.get("paid_at") else 0
        historical = kopecks(confirmed) - sum(kopecks(row.get("applied_rub", row.get("amount_rub"))) for row in history)
        if historical > 0:
            rows.append(_receipt(app, f"{index}:legacy", index, historical,
                                 stage.get("paid_at") or stage.get("payment_confirmed_at"),
                                 stage.get("confirmed_by") if not history else None))
    if not schedule and (app.first_paid_at or app.status in {"in_progress", "closed"}):
        rows.append(_receipt(app, "legacy", 0, kopecks(app.price_rub), app.first_paid_at, None))
    return [row for row in rows if row["amount_kopecks"] > 0]


def _receipt(app, suffix, stage, amount, occurred_at, actor):
    return {
        "id": f"receipt:{app.id}:{suffix}", "type": "customer_receipt", "state": "confirmed",
        "amount_kopecks": amount, "actual_at": occurred_at, "recorded_at": occurred_at,
        "actor_id": actor, "party_id": app.customer_telegram_id, "app_id": app.id,
        "stage": stage, "reference": f"{app.id}:{stage}", "title": app.topic or app.work_type_name,
        "quality": "complete" if occurred_at and actor else "partial",
    }
