"""Single payment confirmation contract (audit CRM-02)."""
from __future__ import annotations

from fastapi import HTTPException

from bot.crm_validators import money_integer, require


def validate_manager_payment_confirm(app, payload: dict) -> int:
    """Return verified amount in rubles. Raises HTTPException on mismatch."""
    require(
        payload.get("receiptVersion") == app.payment_receipt_version and bool(app.payment_receipt_version),
        "Чек изменился. Откройте актуальную карточку",
        409,
    )
    actual_amount = money_integer(payload.get("actualAmount"), "сумму поступления", minimum=1)
    require(
        actual_amount == app.amount_due() and payload.get("bankConfirmed") is True,
        "Проверьте фактическое поступление и сумму платежа",
    )
    return actual_amount


def validate_manager_payment_confirm_model(app, *, receipt_version: str, actual_amount, bank_confirmed) -> int:
    return validate_manager_payment_confirm(
        app,
        {
            "receiptVersion": receipt_version,
            "actualAmount": actual_amount,
            "bankConfirmed": bank_confirmed,
        },
    )


def validate_manager_payment_reject(app, payload: dict) -> str:
    """Shared reject contract (CRM-08)."""
    require(
        payload.get("receiptVersion") == app.payment_receipt_version and bool(app.payment_receipt_version),
        "Чек изменился. Откройте актуальную карточку",
        409,
    )
    reason = str(payload.get("reason") or "").strip()
    require(reason and len(reason) <= 500, "Укажите причину отклонения", 422)
    return reason