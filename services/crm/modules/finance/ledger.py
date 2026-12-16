"""Executor payout statement (Doc 6, section 13)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from bot.domain_models import utc_now_iso

COMPONENTS = {
    "base": "Базовая выплата",
    "checks": "Дополнительные проверки",
    "penalties": "Штрафы",
    "paid_edits": "Платные правки",
    "bonuses": "Бонусы",
    "compensations": "Компенсации",
    "adjustment": "Корректировка",
}
STATUSES = {
    "calculated",
    "pending_manager_review",
    "approved_by_admin",
    "ready_for_payment",
    "paid",
    "rejected",
    "cancelled",
    "correction_required",
}


def new_statement(base_kopecks: int) -> dict[str, Any]:
    return {
        "id": uuid4().hex,
        "base_kopecks": int(base_kopecks or 0),
        "checks_kopecks": 0,
        "penalties_kopecks": 0,
        "paid_edits_kopecks": 0,
        "bonuses_kopecks": 0,
        "compensations_kopecks": 0,
        "adjustments": [],
        "total_kopecks": int(base_kopecks or 0),
        "status": "calculated",
        "history": [{"status": "calculated", "at": utc_now_iso(), "actor_id": "", "reason": "Ведомость рассчитана"}],
        "created_at": utc_now_iso(),
    }


def recalculate(statement: dict[str, Any]) -> int:
    total = (
        int(statement.get("base_kopecks") or 0)
        - int(statement.get("checks_kopecks") or 0)
        - int(statement.get("penalties_kopecks") or 0)
        + int(statement.get("paid_edits_kopecks") or 0)
        + int(statement.get("bonuses_kopecks") or 0)
        + int(statement.get("compensations_kopecks") or 0)
        + sum(int(row.get("amount_kopecks") or 0) for row in statement.get("adjustments", []))
    )
    statement["total_kopecks"] = max(0, total)
    return statement["total_kopecks"]


def statement_lines(statement: dict[str, Any]) -> list[dict[str, Any]]:
    rows = [
        {"kind": "base", "label": COMPONENTS["base"], "amount_kopecks": int(statement.get("base_kopecks") or 0)},
        {"kind": "checks", "label": COMPONENTS["checks"], "amount_kopecks": -int(statement.get("checks_kopecks") or 0)},
        {"kind": "penalties", "label": COMPONENTS["penalties"], "amount_kopecks": -int(statement.get("penalties_kopecks") or 0)},
        {"kind": "paid_edits", "label": COMPONENTS["paid_edits"], "amount_kopecks": int(statement.get("paid_edits_kopecks") or 0)},
        {"kind": "bonuses", "label": COMPONENTS["bonuses"], "amount_kopecks": int(statement.get("bonuses_kopecks") or 0)},
        {"kind": "compensations", "label": COMPONENTS["compensations"], "amount_kopecks": int(statement.get("compensations_kopecks") or 0)},
    ]
    rows.extend(
        {
            "kind": "adjustment",
            "label": row.get("reason") or COMPONENTS["adjustment"],
            "amount_kopecks": int(row.get("amount_kopecks") or 0),
            "reason": row.get("reason") or "",
            "actor_id": row.get("actor_id"),
            "created_at": row.get("created_at"),
        }
        for row in statement.get("adjustments", [])
    )
    return rows


def add_component(statement: dict[str, Any], kind: str, amount_kopecks: int, reason: str = "") -> None:
    if kind in {"base", "checks", "penalties", "paid_edits", "bonuses", "compensations"}:
        statement[f"{kind}_kopecks"] = int(statement.get(f"{kind}_kopecks") or 0) + int(amount_kopecks)
    elif kind == "adjustment":
        statement.setdefault("adjustments", []).append(
            {
                "id": uuid4().hex,
                "amount_kopecks": int(amount_kopecks),
                "reason": str(reason or "")[:1000],
                "created_at": utc_now_iso(),
            }
        )
    else:
        raise ValueError("Неизвестный тип начисления")
    recalculate(statement)


def set_status(statement: dict[str, Any], status: str, *, actor_id: int | str | None = None, reason: str = "") -> None:
    if status not in STATUSES:
        raise ValueError("Неизвестный статус ведомости")
    statement["status"] = status
    statement.setdefault("history", []).append(
        {
            "status": status,
            "at": utc_now_iso(),
            "actor_id": "" if actor_id is None else str(actor_id),
            "reason": str(reason or "")[:1000],
        }
    )


def to_payload(statement: dict[str, Any]) -> dict[str, Any]:
    return {
        **statement,
        "lines": statement_lines(statement),
        "total_rub": round(int(statement.get("total_kopecks") or 0) / 100, 2),
    }
