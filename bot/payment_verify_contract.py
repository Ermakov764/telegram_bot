"""Single payment confirmation contract (audit CRM-02)."""
from __future__ import annotations

from bot.domain_errors import ErrorCode


from bot.domain_validators import money_integer, require


def validate_manager_payment_confirm(app, payload: dict) -> int:
    """Return verified amount in rubles. Raises DomainError on mismatch."""
    require(
        payload.get("receiptVersion") == app.payment_receipt_version and bool(app.payment_receipt_version),
        "Чек изменился. Откройте актуальную карточку",
        ErrorCode.CONFLICT,
    )
    actual_amount = money_integer(payload.get("actualAmount"), "сумму поступления", minimum=1)
    require(
        payload.get("bankConfirmed") is True,
        "Подтвердите фактическое поступление по банковской выписке",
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
        ErrorCode.CONFLICT,
    )
    reason = str(payload.get("reason") or "").strip()
    require(reason and len(reason) <= 500, "Укажите причину отклонения", ErrorCode.VALIDATION_ERROR)
    return reason
