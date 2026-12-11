"""Payment schedules, partial payments and overpayments.

Money values in the project are integer rubles.  A schedule stage stores both
the commercial workflow status (``status``) and the payment lifecycle status
(``payment_status``) to keep Doc 6's distinction between an order and a payment.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from bot.identifiers import payment_code

MIN_PAYMENT_RUB = 500
FIRST_PAYMENT_MIN_PERCENT = 50
MAX_PAYMENTS = 3
PART_TYPES = {"thesis_higher", "thesis_spo", "article_vak1"}
DEFAULT_PARAMS = {
    "first_min_percent": FIRST_PAYMENT_MIN_PERCENT,
    "min_amount_rub": MIN_PAYMENT_RUB,
    "max_payments": MAX_PAYMENTS,
    "first_due_days": 3,
    "next_due_days": 2,
    "max_extensions": 2,
}


def _now(value: datetime | None = None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def schedule_params(store: Any = None) -> dict[str, int]:
    params = dict(DEFAULT_PARAMS)
    if store is not None:
        app_settings = getattr(store, "admin_settings", {}) or {}
        configured = app_settings.get("parameters") if isinstance(app_settings, dict) else None
        if isinstance(configured, dict):
            mapping = {
                "first_min_percent": "payment.first_min_percent",
                "min_amount_rub": "payment.min_amount_rub",
                "max_payments": "payment.max_payments",
                "first_due_days": "payment.first_due_days",
                "next_due_days": "payment.next_due_days",
                "max_extensions": "payment.max_extensions",
            }
            for target, key in mapping.items():
                if key in configured:
                    params[target] = _as_int(configured[key], params[target])
    return params


def default_schedule(
    app: Any,
    *,
    params: dict[str, int] | None = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    params = {**DEFAULT_PARAMS, **(params or {})}
    price = _as_int(getattr(app, "price_rub", None))
    if price <= 0:
        return []
    work_type = str(getattr(app, "work_type_code", "") or "")
    parts = _as_int(getattr(app, "parts_count", 0))
    current = _now(now)
    first_due = current + timedelta(days=params["first_due_days"])
    next_due = current + timedelta(days=params["first_due_days"] + params["next_due_days"])

    if work_type in PART_TYPES and parts >= 2:
        base = price // parts
        amounts = [base] * parts
        amounts[-1] += price - sum(amounts)
        labels = (getattr(app, "work_details", {}) or {}).get("parts") or []
        return [
            _stage(
                sequence=index + 1,
                amount=amount,
                description=str(labels[index]) if index < len(labels) else f"Часть {index + 1}",
                due_at=_iso(first_due if index == 0 else next_due),
                before_delivery=False,
            )
            for index, amount in enumerate(amounts)
        ]

    if price <= 5000:
        return [
            _stage(1, price, "Полная оплата до начала работы", _iso(first_due), False)
        ]

    percent = max(1, min(100, int(params["first_min_percent"])))
    first = price if percent >= 100 else max(1, (price * percent + 99) // 100)
    second = price - first
    if second <= 0:
        return [_stage(1, price, "Полная оплата до начала работы", _iso(first_due), False)]
    return [
        _stage(1, first, f"Аванс {percent}% до начала работы", _iso(first_due), False),
        _stage(2, second, f"Остаток {100 - percent}% до выдачи работы", _iso(next_due), True),
    ]


def _stage(
    sequence: int,
    amount: int,
    description: str,
    due_at: str,
    before_delivery: bool,
) -> dict[str, Any]:
    return {
        "id": uuid4().hex,
        "sequence": sequence,
        "payment_code": payment_code(sequence),
        "description": description,
        "name": description,
        "amount_rub": int(amount),
        "confirmed_amount_rub": 0,
        "credited_rub": 0,
        "overpayment_rub": 0,
        "status": "pending" if sequence > 1 else "awaiting_payment",
        "payment_status": "awaiting_payment" if sequence == 1 else "created",
        "due_at": due_at,
        "extensions": [],
        "receipts": [],
        "before_delivery": bool(before_delivery),
        "activated_at": due_at if sequence == 1 else None,
        "requisites_sent_at": None,
        "customer_reported_at": None,
        "confirmed_by": None,
        "manager_comment": "",
    }


def normalize_schedule(
    stages: list[dict[str, Any]],
    *,
    price_rub: int,
    work_type_code: str = "",
    parts_count: int = 0,
    params: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    """Validate a custom schedule and fill missing technical fields."""

    params = {**DEFAULT_PARAMS, **(params or {})}
    if not stages:
        raise ValueError("График платежей пуст")
    is_parts = work_type_code in PART_TYPES and parts_count >= 2
    max_payments = params["max_payments"] if not is_parts else max(parts_count, len(stages))
    if len(stages) > max_payments:
        raise ValueError(f"Максимум {max_payments} платежей")
    normalized: list[dict[str, Any]] = []
    total = 0
    for index, row in enumerate(stages):
        amount = _as_int(row.get("amount_rub"), 0)
        if amount <= 0:
            raise ValueError("Сумма платежа должна быть положительной")
        if amount < params["min_amount_rub"] and not is_parts:
            raise ValueError(f"Минимальный платёж — {params['min_amount_rub']} ₽")
        total += amount
        stage = _stage(
            index + 1,
            amount,
            str(row.get("description") or row.get("name") or f"Платёж {index + 1}")[:1000],
            str(row.get("due_at") or _iso(_now() + timedelta(days=params["first_due_days"] if index == 0 else params["next_due_days"]))),
            bool(row.get("before_delivery", False)),
        )
        for key in (
            "executor_fee_kopecks",
            "executor_deadline",
            "executor_id",
            "material_package",
            "spec_version",
            "committed_description",
            "revision_state",
            "excluded_executor_ids",
            "spec_offers",
            "result_versions",
        ):
            if key in row:
                stage[key] = row[key]
        normalized.append(stage)
    if total != price_rub:
        raise ValueError("Сумма графика должна совпадать с ценой заказа")
    first = normalized[0]["amount_rub"]
    if len(normalized) > 1:
        required = price_rub * params["first_min_percent"] / 100
        if first < required:
            raise ValueError(f"Первый платёж — не менее {params['first_min_percent']}%")
    return normalized



def build_schedule(
    app: Any,
    *,
    mode: str = "auto",
    custom: list[dict[str, Any]] | None = None,
    store: Any = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    params = schedule_params(store)
    price = _as_int(getattr(app, "price_rub", None))
    if mode == "single":
        return [
            _stage(
                1,
                price,
                "Полная оплата до начала работы",
                _iso(_now(now) + timedelta(days=params["first_due_days"])),
                False,
            )
        ] if price > 0 else []
    if mode == "fifty_fifty":
        if price <= 5000:
            return default_schedule(app, params=params, now=now)
        first = (price + 1) // 2
        current = _now(now)
        return [
            _stage(
                1,
                first,
                "Аванс 50% до начала работы",
                _iso(current + timedelta(days=params["first_due_days"])),
                False,
            ),
            _stage(
                2,
                price - first,
                "Остаток 50% до выдачи работы",
                _iso(current + timedelta(days=params["first_due_days"] + params["next_due_days"])),
                True,
            ),
        ]
    if mode == "custom" and custom:
        return normalize_schedule(
            custom,
            price_rub=price,
            work_type_code=str(getattr(app, "work_type_code", "") or ""),
            parts_count=_as_int(getattr(app, "parts_count", 0)),
            params=params,
        )
    return default_schedule(app, params=params, now=now)


def payment_identifier(stage: dict[str, Any], order: Any | None = None) -> str:
    code = str(stage.get("payment_code") or payment_code(_as_int(stage.get("sequence"), 1)))
    number = getattr(order, "number", "") if order is not None else ""
    return f"{number} {code}".strip()


def due_remaining(stage: dict[str, Any]) -> int:
    confirmed = stage.get("confirmed_amount_rub")
    if confirmed is None and stage.get("paid_at"):
        confirmed = stage.get("amount_rub")
    return max(
        0,
        _as_int(stage.get("amount_rub"))
        - _as_int(confirmed)
        - _as_int(stage.get("credited_rub")),
    )


def confirmed_total(stage: dict[str, Any]) -> int:
    return _as_int(stage.get("confirmed_amount_rub")) + _as_int(stage.get("credited_rub"))


def is_confirmed(stage: dict[str, Any]) -> bool:
    status = str(stage.get("payment_status") or "")
    return due_remaining(stage) == 0 and (
        status in {"confirmed", "overpaid", "in_progress", "accepted"}
        or bool(stage.get("paid_at"))
        or _as_int(stage.get("credited_rub")) >= _as_int(stage.get("amount_rub"))
    )


def current_stage(app: Any) -> dict[str, Any] | None:
    schedule = getattr(app, "payment_schedule", None) or []
    if not schedule:
        return None
    index = min(max(0, _as_int(getattr(app, "current_stage", 0))), len(schedule) - 1)
    return schedule[index]


def next_unconfirmed(app: Any) -> tuple[int, dict[str, Any]] | None:
    schedule = getattr(app, "payment_schedule", None) or []
    for index, stage in enumerate(schedule):
        if not is_confirmed(stage):
            return index, stage
    return None


def has_pending_before_delivery(app: Any) -> bool:
    schedule = getattr(app, "payment_schedule", None) or []
    return any(stage.get("before_delivery") and not is_confirmed(stage) for stage in schedule)


def activate_stage(
    app: Any,
    index: int,
    *,
    store: Any = None,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    schedule = getattr(app, "payment_schedule", None) or []
    if index < 0 or index >= len(schedule):
        return None
    stage = schedule[index]
    app.current_stage = index
    if not is_confirmed(stage) and stage.get("status") in {"pending", "created"}:
        stage["status"] = "awaiting_payment"
        stage["payment_status"] = "awaiting_payment"
    if not stage.get("activated_at"):
        stage["activated_at"] = _iso(_now(now))
        stage["due_at"] = _iso(
            _now(now) + timedelta(days=schedule_params(store)["next_due_days"])
        )
        stage["requisites_sent_at"] = stage["activated_at"]
    stages = getattr(app, "payment_stages", None)
    if isinstance(stages, list) and stages:
        try:
            stages[index].update(stage)
        except IndexError:
            pass
    return stage



def apply_confirmed_amount(
    app: Any,
    actual_rub: int,
    *,
    manager_id: int | None = None,
    now: datetime | None = None,
    stage_index: int | None = None,
) -> dict[str, Any]:
    """Apply a verified bank amount to the requested (or current) payment.

    Returns ``{kind, due_before, remaining, overpayment, stage, next_stage}``.
    ``kind`` is ``paid``, ``partially_paid`` or ``overpaid``.
    """

    if stage_index is None:
        stage = current_stage(app)
    else:
        schedule = getattr(app, "payment_schedule", None) or []
        index = int(stage_index)
        stage = schedule[index] if 0 <= index < len(schedule) else None
    if stage is None:
        price = _as_int(getattr(app, "price_rub", None))
        stage = _stage(1, price, "Полная оплата", _iso(_now(now)), False)
        app.payment_schedule = [stage]
    due_before = due_remaining(stage)
    actual = max(0, int(actual_rub))
    applied = min(due_before, actual)
    stage["confirmed_amount_rub"] = _as_int(stage.get("confirmed_amount_rub")) + applied
    if manager_id is not None:
        stage["confirmed_by"] = int(manager_id)
    stage["payment_confirmed_at"] = _iso(_now(now))
    stage.setdefault("confirmed_history", []).append(
        {
            "amount_rub": actual,
            "applied_rub": applied,
            "manager_id": manager_id,
            "at": _iso(_now(now)),
        }
    )
    overpayment = max(0, actual - due_before)
    result: dict[str, Any] = {
        "kind": "paid",
        "due_before": due_before,
        "remaining": 0,
        "overpayment": 0,
        "stage": stage,
        "next_stage": None,
    }
    if due_remaining(stage) > 0:
        stage["payment_status"] = "partially_paid"
        stage["status"] = "partially_paid"
        result.update(kind="partially_paid", remaining=due_remaining(stage))
        return result
    if overpayment:
        stage["overpayment_rub"] = _as_int(stage.get("overpayment_rub")) + overpayment
        stage["payment_status"] = "overpaid"
        result.update(kind="overpaid", overpayment=overpayment)
    else:
        stage["payment_status"] = "confirmed"
    stage["paid_at"] = _iso(_now(now))
    if overpayment:
        next_row = next_unconfirmed(app)
        if next_row:
            _next_index, next_stage = next_row
            credit = min(due_remaining(next_stage), overpayment)
            if credit:
                next_stage["credited_rub"] = _as_int(next_stage.get("credited_rub")) + credit
                next_stage["credit_source"] = stage.get("payment_code")
                if due_remaining(next_stage) == 0:
                    next_stage["payment_status"] = "confirmed"
                overpayment -= credit
            result["next_stage"] = next_stage
        result["overpayment"] = overpayment
        if overpayment:
            stage["overpayment_rub"] = overpayment
    stage["status"] = "in_progress"
    return result


def extend_payment(
    app: Any,
    index: int,
    *,
    days: int = 2,
    reason: str = "",
    manager_id: int | None = None,
    store: Any = None,
    now: datetime | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    schedule = getattr(app, "payment_schedule", None) or []
    if index < 0 or index >= len(schedule):
        return None, "Платёж не найден"
    stage = schedule[index]
    if is_confirmed(stage):
        return None, "Платёж уже подтверждён"
    params = schedule_params(store)
    extensions = stage.setdefault("extensions", [])
    if len(extensions) >= params["max_extensions"]:
        return None, f"Допустимо не более {params['max_extensions']} продлений"
    try:
        due = datetime.fromisoformat(str(stage.get("due_at")))
    except (TypeError, ValueError):
        due = _now(now)
    stage["due_at"] = _iso(due + timedelta(days=max(1, int(days))))
    extensions.append(
        {
            "days": max(1, int(days)),
            "reason": str(reason or "")[:500],
            "manager_id": manager_id,
            "at": _iso(_now(now)),
        }
    )
    if stage.get("payment_status") == "expired":
        stage["payment_status"] = (
            "partially_paid" if _as_int(stage.get("confirmed_amount_rub")) else "awaiting_payment"
        )
    return stage, None


def schedule_summary(app: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for stage in getattr(app, "payment_schedule", None) or []:
        rows.append(
            {
                "sequence": _as_int(stage.get("sequence")),
                "payment_code": stage.get("payment_code") or payment_code(_as_int(stage.get("sequence"), 1)),
                "description": stage.get("description") or stage.get("name") or "",
                "amount_rub": _as_int(stage.get("amount_rub")),
                "confirmed_amount_rub": _as_int(stage.get("confirmed_amount_rub")),
                "credited_rub": _as_int(stage.get("credited_rub")),
                "due_rub": due_remaining(stage),
                "overpayment_rub": _as_int(stage.get("overpayment_rub")),
                "payment_status": stage.get("payment_status") or "",
                "due_at": stage.get("due_at"),
                "before_delivery": bool(stage.get("before_delivery")),
                "extensions": list(stage.get("extensions") or []),
            }
        )
    return rows

