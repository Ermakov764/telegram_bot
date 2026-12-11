"""Owner analytics and finance projections built on authoritative CRM objects."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from bot.owner_model import (
    FINANCE_TYPES,
    in_period,
    metric,
    money_rub,
    now_iso,
    now_utc,
    parse_dt,
    percent,
    period as owner_period,
)


def _percentile(values: Iterable[float], p: float) -> float | None:
    rows = sorted(float(value) for value in values if value is not None)
    if not rows:
        return None
    index = (len(rows) - 1) * p
    low, high = int(index), min(int(index) + 1, len(rows) - 1)
    value = rows[low] + (rows[high] - rows[low]) * (index - low)
    return round(value, 2)


def _order(st, app):
    return st.order_for_application(app.id)


def _paid_stages(app) -> list[dict[str, Any]]:
    return [stage for stage in (app.payment_stages or []) if stage.get("paid_at")]


def _stage_amount_kopecks(stage: dict[str, Any]) -> int:
    value = stage.get("amount_rub")
    if value is None:
        value = stage.get("price_rub")
    return int(round(float(value or 0) * 100))


def _paid_kopecks(app) -> int:
    # Staged orders are paid strictly by stage. A missing paid_at on every stage
    # is not an implicit full prepayment, even if the application is in progress.
    if app.payment_stages:
        return sum(_stage_amount_kopecks(stage) for stage in _paid_stages(app))
    if app.first_paid_at or app.status in {"in_progress", "closed"}:
        return int(round(float(app.price_rub or 0) * 100))
    return 0


def _first_paid_at(st, app) -> str | None:
    stages = _paid_stages(app)
    if stages:
        return min((stage.get("paid_at") for stage in stages), default=None)
    if app.first_paid_at:
        return app.first_paid_at
    order = _order(st, app)
    if order and (app.status in {"in_progress", "closed"} or order.status not in {"awaiting_executor", "cancelled"}):
        return order.created_at
    return None


def _submitted(app) -> bool:
    return app.status != "draft"


def _completed(st, app) -> bool:
    order = _order(st, app)
    return bool(order and order.status == "closed")


def _app_source(app) -> dict[str, Any]:
    return dict((getattr(app, "manager_panel", {}) or {}).get("source_snapshot") or {})


def _category(app) -> str:
    return (app.work_type_name or app.work_type_code or "Без категории").strip()


def _local_day(value: Any, timezone_name: str) -> str:
    """Calendar day in the owner's timezone, not the UTC day of the source value."""
    parsed = parse_dt(value)
    if not parsed:
        return str(value or "")[:10]
    try:
        zone = ZoneInfo(timezone_name)
    except Exception:
        zone = ZoneInfo("Europe/Moscow")
    return parsed.astimezone(zone).date().isoformat()


def _manager_of(app) -> int | None:
    value = (getattr(app, "manager_panel", {}) or {}).get("owner_id")
    return int(value) if value else None


def _order_accrued_kopecks(st, app) -> int:
    if app.payment_stages:
        return sum(
            int(stage.get("executor_fee_kopecks") or 0)
            for stage in app.payment_stages if stage.get("paid_at")
        )
    order = _order(st, app)
    return int(order.executor_payout_kopecks or 0) if order else 0


def _direct_accruals_for_period(st, start, end) -> int:
    """Executor accruals attributed to the month in which each stage was paid."""
    total = 0
    for app in st.applications.values():
        if app.payment_stages:
            total += sum(
                int(stage.get("executor_fee_kopecks") or 0)
                for stage in app.payment_stages
                if stage.get("paid_at") and in_period(stage.get("paid_at"), start, end)
            )
            continue
        if not in_period(_first_paid_at(st, app), start, end):
            continue
        order = _order(st, app)
        if order:
            total += int(order.executor_payout_kopecks or 0)
    return total


def _receipt_rows(st) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for app in st.applications.values():
        order = _order(st, app)
        stages = _paid_stages(app)
        if stages:
            for index, stage in enumerate(app.payment_stages or []):
                if not stage.get("paid_at"):
                    continue
                rows.append({
                    "id": f"receipt:{app.id}:{index}", "type": "customer_receipt",
                    "state": "confirmed", "amount_kopecks": _stage_amount_kopecks(stage),
                    "actual_at": stage.get("paid_at"), "recorded_at": stage.get("paid_at"),
                    "actor_id": _manager_of(app), "app_id": app.id,
                    "order_id": order.id if order else None, "stage": index,
                    "reference": f"{app.id}:{index}", "title": app.topic or app.work_type_name,
                    "quality": "complete",
                })
        elif not app.payment_stages and (paid := _paid_kopecks(app)):
            rows.append({
                "id": f"receipt:{app.id}:0", "type": "customer_receipt",
                "state": "confirmed", "amount_kopecks": paid,
                "actual_at": _first_paid_at(st, app),
                "recorded_at": app.first_paid_at or _first_paid_at(st, app),
                "actor_id": _manager_of(app), "app_id": app.id,
                "order_id": order.id if order else None, "stage": 0,
                "reference": f"{app.id}:0", "title": app.topic or app.work_type_name,
                "quality": "complete" if app.first_paid_at else "partial",
            })
        if order and order.refund and order.refund.get("status") == "paid":
            rows.append({
                "id": f"refund:{order.id}", "type": "customer_refund",
                "state": "confirmed",
                "amount_kopecks": int(round(float(order.refund.get("amount_rub") or 0) * 100)),
                "actual_at": order.refund.get("paid_at"), "recorded_at": order.refund.get("paid_at"),
                "actor_id": order.refund.get("paid_by"), "app_id": app.id,
                "order_id": order.id, "stage": None, "reference": order.id,
                "title": f"Возврат · {app.topic or app.work_type_name}", "quality": "complete",
            })
    return rows


def _payout_rows(st) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for payout in st.executor_payouts:
        if payout.get("status") != "paid":
            continue
        order = st.orders.get(payout.get("order_id") or "")
        app = st.applications.get(order.application_id) if order else None
        rows.append({
            "id": f"executor_payout:{payout.get('id')}", "type": "executor_payout",
            "state": "confirmed", "amount_kopecks": int(payout.get("amount_kopecks") or 0),
            "actual_at": payout.get("paid_at") or payout.get("created_at"),
            "recorded_at": payout.get("paid_at") or payout.get("created_at"),
            "actor_id": payout.get("paid_by"), "app_id": app.id if app else None,
            "order_id": payout.get("order_id"), "stage": payout.get("stage"),
            "reference": payout.get("id"),
            "title": f"Выплата исполнителю · {app.topic if app else ''}".strip(),
            "quality": "complete",
        })
    for payout in getattr(st, "owner_manager_payouts", []) or []:
        rows.append({
            "id": f"manager_payout:{payout.get('id')}", "type": "manager_payout",
            "state": "confirmed", "amount_kopecks": int(payout.get("amount_kopecks") or 0),
            "actual_at": payout.get("actual_at") or payout.get("created_at"),
            "recorded_at": payout.get("recorded_at") or payout.get("created_at"),
            "actor_id": payout.get("created_by"), "app_id": None, "order_id": None,
            "stage": None, "reference": payout.get("external_ref") or payout.get("id"),
            "title": f"Выплата менеджеру {payout.get('manager_id')}", "quality": "complete",
        })
    return rows


def _expense_rows(st) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for stat in getattr(st, "owner_ad_stats", []) or []:
        if stat.get("metric") != "spend" or stat.get("state") == "rejected":
            continue
        amount = int(stat.get("amount_kopecks") or int(round(float(stat.get("value") or 0) * 100)))
        rows.append({
            "id": f"advertising:{stat.get('id')}", "type": "advertising_payment",
            "state": "confirmed", "amount_kopecks": amount,
            "actual_at": stat.get("actual_at") or stat.get("created_at"),
            "recorded_at": stat.get("created_at"), "actor_id": stat.get("created_by"),
            "app_id": None, "order_id": None, "stage": None,
            "reference": stat.get("external_key") or stat.get("id"),
            "campaign_id": stat.get("campaign_id"), "title": "Фактический расход рекламы",
            "quality": "complete" if stat.get("source") != "manual" else "partial",
        })
    for expense in getattr(st, "owner_other_expenses", []) or []:
        if expense.get("state") != "paid":
            continue
        rows.append({
            "id": f"expense:{expense.get('id')}", "type": "other_actual_expense",
            "state": "confirmed", "amount_kopecks": int(expense.get("amount_kopecks") or 0),
            "actual_at": expense.get("paid_at") or expense.get("created_at"),
            "recorded_at": expense.get("created_at"), "actor_id": expense.get("created_by"),
            "app_id": None, "order_id": None, "stage": None,
            "reference": expense.get("id"), "title": expense.get("title") or "Прочий расход",
            "quality": "complete",
        })
    return rows


def _payment_operations(st) -> list[dict[str, Any]]:
    rows = _receipt_rows(st) + _payout_rows(st) + _expense_rows(st)
    rows.sort(key=lambda row: str(row.get("actual_at") or ""), reverse=True)
    return rows


def finance_operations(st, *, date_from=None, date_to=None, kind="all", timezone_name=None) -> dict:
    start, end, tz = owner_period(date_from, date_to, timezone_name)
    rows = [
        row for row in _payment_operations(st)
        if in_period(row.get("actual_at"), start, end)
        and (kind in ("all", "", None) or row["type"] == kind)
    ]
    for row in rows:
        row["type_label"] = FINANCE_TYPES.get(row["type"], row["type"])
        row["amount_rub"] = money_rub(row["amount_kopecks"])
    return {
        "operations": rows,
        "typeLabels": FINANCE_TYPES,
        "period": {"from": start.isoformat(), "to_exclusive": end.isoformat(), "timezone": tz},
    }


def _manager_obligation_rows(st) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    accruals = list(getattr(st, "owner_accruals", []) or [])
    corrections: dict[str, int] = defaultdict(int)
    for row in accruals:
        if row.get("correction_of") and row.get("state") != "reversed":
            corrections[str(row["correction_of"])] += int(row.get("amount_kopecks") or 0)
    for accrual in accruals:
        if accrual.get("state") == "reversed" or accrual.get("correction_of"):
            continue
        paid = sum(
            int(part.get("amount_kopecks") or 0)
            for payout in getattr(st, "owner_manager_payouts", []) or []
            for part in payout.get("allocations", [])
            if part.get("accrual_id") == accrual.get("id")
        )
        amount = max(0, int(accrual.get("amount_kopecks") or 0) + corrections[str(accrual.get("id"))])
        outstanding = max(0, amount - paid)
        if not outstanding:
            continue
        rows.append({
            "id": f"manager:{accrual.get('id')}", "type": "manager_payable",
            "type_label": "Выплата менеджеру", "amount_kopecks": amount,
            "paid_kopecks": paid, "outstanding_kopecks": outstanding,
            "due_at": accrual.get("due_at"), "known_date": bool(accrual.get("due_at")),
            "condition": "due", "manager_id": accrual.get("manager_id"),
            "source": f"Начисление {accrual.get('id')}", "order_id": accrual.get("order_id"),
        })
    return rows


def finance_obligations(st) -> dict:
    rows: list[dict[str, Any]] = []
    for app in st.applications.values():
        order = _order(st, app)
        for index, stage in enumerate(app.payment_stages or []):
            if stage.get("paid_at"):
                continue
            # Closed/cancelled/refunded applications must not create future receivables.
            if app.status in {"closed", "cancelled", "refunded"}:
                continue
            amount = _stage_amount_kopecks(stage)
            rows.append({
                "id": f"customer:{app.id}:{index}", "type": "customer_receivable",
                "type_label": "Ожидаемое поступление", "amount_kopecks": amount,
                "paid_kopecks": 0, "outstanding_kopecks": amount,
                "due_at": stage.get("customer_deadline"),
                "known_date": bool(stage.get("customer_deadline")),
                "condition": "due" if index == app.current_stage else "conditional",
                "stage_status": stage.get("status"),
                "manager_id": _manager_of(app), "source": f"Этап {index + 1} · {app.topic}",
                "order_id": order.id if order else None,
            })
        if not app.payment_stages and app.status == "awaiting_payment" and app.price_rub:
            amount = int(round(float(app.price_rub) * 100))
            rows.append({
                "id": f"customer:{app.id}:0", "type": "customer_receivable",
                "type_label": "Ожидаемое поступление", "amount_kopecks": amount,
                "paid_kopecks": 0, "outstanding_kopecks": amount,
                "due_at": app.customer_deadline_at, "known_date": bool(app.customer_deadline_at),
                "condition": "due", "manager_id": _manager_of(app),
                "source": app.topic or app.work_type_name, "order_id": None,
            })
        if order and order.refund and order.refund.get("status") != "paid":
            amount = int(round(float(order.refund.get("amount_rub") or 0) * 100))
            rows.append({
                "id": f"refund:{order.id}", "type": "refund", "type_label": "Возврат к выплате",
                "amount_kopecks": amount, "paid_kopecks": 0, "outstanding_kopecks": amount,
                "due_at": None, "known_date": False, "condition": "due",
                "manager_id": _manager_of(app), "source": f"Возврат · {app.topic}",
                "order_id": order.id,
            })
        if order and order.executor_telegram_id and order.status in {"payout_pending", "closed"}:
            amount = int(order.executor_payout_kopecks or 0)
            paid = sum(
                int(payout.get("amount_kopecks") or 0)
                for payout in st.executor_payouts
                if payout.get("order_id") == order.id and payout.get("status") == "paid"
            )
            outstanding = max(0, amount - paid)
            if outstanding:
                rows.append({
                    "id": f"executor:{order.id}", "type": "executor_payable",
                    "type_label": "Выплата исполнителю", "amount_kopecks": amount,
                    "paid_kopecks": paid, "outstanding_kopecks": outstanding,
                    "due_at": None, "known_date": False, "condition": "due",
                    "manager_id": _manager_of(app), "source": f"Заказ · {app.topic}",
                    "order_id": order.id,
                })
    rows.extend(_manager_obligation_rows(st))
    incoming = sum(row["outstanding_kopecks"] for row in rows if row["type"] == "customer_receivable")
    outgoing = sum(row["outstanding_kopecks"] for row in rows if row["type"] != "customer_receivable")
    return {
        "rows": rows,
        "totals": {
            "incoming_kopecks": incoming, "incoming_rub": money_rub(incoming),
            "outgoing_kopecks": outgoing, "outgoing_rub": money_rub(outgoing),
            "overdue": sum(
                1 for row in rows
                if (due := parse_dt(row.get("due_at"))) and due < now_utc()
            ),
            "no_date": sum(1 for row in rows if not row.get("known_date")),
            "conditional": sum(1 for row in rows if row.get("condition") == "conditional"),
        },
        "as_of": now_iso(),
    }


def finance_summary(st, *, date_from=None, date_to=None, timezone_name=None) -> dict:
    start, end, tz = owner_period(date_from, date_to, timezone_name)
    ops = [row for row in _payment_operations(st) if in_period(row.get("actual_at"), start, end)]
    sums: dict[str, int] = defaultdict(int)
    for row in ops:
        sums[row["type"]] += int(row.get("amount_kopecks") or 0)
    receipts = sums["customer_receipt"]
    refunds = sums["customer_refund"]
    executor_paid = sums["executor_payout"]
    manager_paid = sums["manager_payout"]
    advertising = sums["advertising_payment"]
    other = sums["other_actual_expense"]
    net_receipts = receipts - refunds
    direct_accruals = _direct_accruals_for_period(st, start, end)
    manager_accrued = sum(
        int(row.get("amount_kopecks") or 0)
        for row in getattr(st, "owner_accruals", []) or []
        if in_period(row.get("created_at"), start, end) and row.get("state") != "reversed"
    )
    contribution = net_receipts - direct_accruals - manager_accrued
    cashflow = net_receipts - executor_paid - manager_paid - advertising - other
    obligations = finance_obligations(st)
    return {
        "period": {"from": start.isoformat(), "to_exclusive": end.isoformat(), "timezone": tz},
        "metrics": [
            metric("receipts", "Поступления", money_rub(receipts), unit="rub"),
            metric("refunds", "Возвраты", money_rub(refunds), unit="rub"),
            metric("net_receipts", "Чистые поступления", money_rub(net_receipts), unit="rub",
                   numerator=receipts, denominator=receipts),
            metric("executor_payouts", "Выплачено исполнителям", money_rub(executor_paid), unit="rub"),
            metric("manager_payouts", "Выплачено менеджерам", money_rub(manager_paid), unit="rub"),
            metric("advertising", "Оплаченная реклама", money_rub(advertising), unit="rub"),
            metric("other_expenses", "Прочие фактические расходы", money_rub(other), unit="rub"),
            metric("cashflow", "Фактический денежный поток", money_rub(cashflow), unit="rub",
                   definition="Поступления − возвраты − фактические выплаты и расходы"),
            metric("direct_accruals", "Начислено исполнителям", money_rub(direct_accruals), unit="rub"),
            metric("manager_accruals", "Начислено менеджерам", money_rub(manager_accrued), unit="rub"),
            metric("contribution", "Маржинальный результат", money_rub(contribution), unit="rub",
                   definition="Чистые поступления − начисленные прямые вознаграждения"),
            metric("margin", "Маржинальность", percent(contribution, net_receipts), unit="percent",
                   numerator=contribution, denominator=net_receipts),
        ],
        "obligationTotals": obligations["totals"],
        "quality": {
            "complete": all(row.get("quality") == "complete" for row in ops),
            "note": "Маржинальный результат управленческий, не бухгалтерская прибыль.",
        },
    }


def _apps_created(st, start, end) -> list:
    return [app for app in st.applications.values() if in_period(app.created_at, start, end)]


def sales_analytics(st, *, date_from=None, date_to=None, timezone_name=None) -> dict:
    start, end, tz = owner_period(date_from, date_to, timezone_name)
    apps = _apps_created(st, start, end)
    submitted = [app for app in apps if _submitted(app)]
    quoted = [app for app in submitted if app.quoted_at]
    paid = [app for app in submitted if _first_paid_at(st, app)]
    completed = [app for app in paid if _completed(st, app)]
    refunded = [
        app for app in paid
        if (order := _order(st, app)) and order.refund and order.refund.get("status") == "paid"
    ]
    closed_no_refund = [app for app in completed if app not in refunded]
    response_hours = []
    for app in submitted:
        order = _order(st, app)
        first = parse_dt(app.created_at)
        quote_at = parse_dt(app.quoted_at) or parse_dt(order.created_at if order else None)
        if first and quote_at and quote_at >= first:
            response_hours.append((quote_at - first).total_seconds() / 3600)
    daily: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for app in apps:
        day = _local_day(app.created_at, tz)
        daily[day]["submitted"] += 1
        if _first_paid_at(st, app):
            daily[day]["paid"] += 1
    rows = [
        {"date": day, "submitted": value["submitted"], "paid": value["paid"]}
        for day, value in sorted(daily.items())
    ]
    metrics = [
        metric("applications_submitted", "Отправлено заявок", len(submitted),
               numerator=len(submitted), denominator=len(apps), sample_size=len(apps),
               drilldown="sales:submitted"),
        metric("applications_quoted", "Получили предложение", len(quoted),
               numerator=len(quoted), denominator=len(submitted), sample_size=len(submitted),
               drilldown="sales:quoted"),
        metric("orders_first_paid", "Заказы с первой оплатой", len(paid),
               numerator=len(paid), denominator=len(submitted), sample_size=len(submitted),
               drilldown="sales:paid"),
        metric("conversion_submitted_paid", "Конверсия заявки в оплату",
               percent(len(paid), len(submitted)), unit="percent",
               numerator=len(paid), denominator=len(submitted), sample_size=len(submitted),
               drilldown="sales:paid"),
        metric("orders_completed", "Завершённые заказы", len(completed),
               numerator=len(completed), denominator=len(paid), sample_size=len(paid),
               drilldown="sales:completed"),
        metric("closed_no_refund", "Закрыто без возврата", len(closed_no_refund),
               numerator=len(closed_no_refund), denominator=len(completed), sample_size=len(completed)),
        metric("first_response_p50_hours", "Первый ответ, p50", _percentile(response_hours, 0.5),
               unit="hours", sample_size=len(response_hours), quality="partial" if not response_hours else "complete"),
        metric("first_response_p90_hours", "Первый ответ, p90", _percentile(response_hours, 0.9),
               unit="hours", sample_size=len(response_hours), quality="partial" if not response_hours else "complete"),
    ]
    return {
        "period": {"from": start.isoformat(), "to_exclusive": end.isoformat(), "timezone": tz},
        "metrics": metrics,
        "funnel": [
            {"id": "created", "label": "Создано", "value": len(apps)},
            {"id": "submitted", "label": "Отправлено", "value": len(submitted)},
            {"id": "quoted", "label": "Предложение", "value": len(quoted)},
            {"id": "paid", "label": "Первая оплата", "value": len(paid)},
            {"id": "completed", "label": "Завершено", "value": len(completed)},
            {"id": "no_refund", "label": "Закрыто без возврата", "value": len(closed_no_refund)},
        ],
        "daily": rows,
        "pending": len([app for app in submitted if not app.quoted_at]),
        "quality": {"mode": "cohort", "as_of": now_iso(), "complete": True},
    }


def category_analytics(st, *, date_from=None, date_to=None, timezone_name=None) -> dict:
    start, end, tz = owner_period(date_from, date_to, timezone_name)
    groups: dict[str, dict[str, Any]] = defaultdict(lambda: {
        "category": "", "applications": 0, "paid_orders": 0, "receipts_kopecks": 0,
        "refunds_kopecks": 0, "accruals_kopecks": 0, "completed": 0, "revisions": 0,
    })
    for app in _apps_created(st, start, end):
        name = _category(app)
        group = groups[name]
        group["category"] = name
        group["applications"] += 1
        if _first_paid_at(st, app):
            group["paid_orders"] += 1
            group["receipts_kopecks"] += _paid_kopecks(app)
            order = _order(st, app)
            if order:
                group["revisions"] += len(getattr(order, "revision_events", []) or [])
                if order.refund and order.refund.get("status") == "paid":
                    group["refunds_kopecks"] += int(round(float(order.refund.get("amount_rub") or 0) * 100))
                group["completed"] += 1 if order.status == "closed" else 0
                group["accruals_kopecks"] += _order_accrued_kopecks(st, app)
    rows = []
    for group in groups.values():
        net = group["receipts_kopecks"] - group["refunds_kopecks"]
        margin = net - group["accruals_kopecks"]
        rows.append({
            **group,
            "receipts_rub": money_rub(group["receipts_kopecks"]),
            "refunds_rub": money_rub(group["refunds_kopecks"]),
            "accruals_rub": money_rub(group["accruals_kopecks"]),
            "margin_rub": money_rub(margin),
            "conversion": percent(group["paid_orders"], group["applications"]),
            "margin_percent": percent(margin, net),
        })
    rows.sort(key=lambda row: row["receipts_kopecks"], reverse=True)
    return {
        "period": {"from": start.isoformat(), "to_exclusive": end.isoformat(), "timezone": tz},
        "rows": rows,
        "metrics": [
            metric("categories", "Категорий с заявками", len(rows)),
            metric("category_receipts", "Поступления по категориям",
                   money_rub(sum(row["receipts_kopecks"] for row in rows)), unit="rub"),
            metric("category_margin", "Маржинальный результат категорий",
                   money_rub(sum(row["receipts_kopecks"] - row["refunds_kopecks"] - row["accruals_kopecks"] for row in rows)),
                   unit="rub"),
        ],
        "quality": {"complete": True, "definition": "Категория зафиксирована в заявке; суммы не дублируются между категориями."},
    }


def team_analytics(st, *, date_from=None, date_to=None, timezone_name=None) -> dict:
    start, end, tz = owner_period(date_from, date_to, timezone_name)
    from bot.owner_model import manager_rows

    rows = []
    known = {row["id"] for row in manager_rows(st)}
    for app in st.applications.values():
        owner_id = _manager_of(app)
        if owner_id:
            known.add(owner_id)
    for manager_id in sorted(known):
        owned = [app for app in st.applications.values() if _manager_of(app) == manager_id]
        in_period_apps = [app for app in owned if in_period(app.created_at, start, end)]
        paid_apps = [app for app in in_period_apps if _first_paid_at(st, app)]
        completed = [app for app in paid_apps if _completed(st, app)]
        receipts = sum(_paid_kopecks(app) for app in paid_apps)
        refunds = sum(
            int(round(float((_order(st, app).refund or {}).get("amount_rub") or 0) * 100))
            for app in paid_apps
            if _order(st, app) and _order(st, app).refund and _order(st, app).refund.get("status") == "paid"
        )
        transfers_in = sum(
            len([row for row in app.manager_panel.get("transfers", []) if row.get("to") == manager_id])
            for app in st.applications.values()
        )
        transfers_out = sum(
            len([row for row in app.manager_panel.get("transfers", []) if row.get("from") == manager_id])
            for app in st.applications.values()
        )
        rows.append({
            "id": manager_id, "name": f"Менеджер {manager_id}",
            "applications": len(in_period_apps), "paid_orders": len(paid_apps),
            "completed": len(completed), "receipts_rub": money_rub(receipts),
            "refunds_rub": money_rub(refunds), "conversion": percent(len(paid_apps), len(in_period_apps)),
            "active_now": len([app for app in owned if app.status not in {"closed", "cancelled"}]),
            "open_tasks": sum(1 for task in st.work_tasks.values() if task.claimed_by == manager_id and task.status in {"queued", "claimed"}),
            "transfers_in": transfers_in, "transfers_out": transfers_out,
            "issue_count": len((st.manager_workspace.get(str(manager_id)) or {}).get("issues") or []),
        })
    return {
        "period": {"from": start.isoformat(), "to_exclusive": end.isoformat(), "timezone": tz},
        "rows": rows,
        "metrics": [
            metric("team_size", "Менеджеров с работой", len(rows)),
            metric("team_paid_orders", "Оплаченных заказов команды", sum(row["paid_orders"] for row in rows)),
            metric("team_receipts", "Поступления команды", round(sum(row["receipts_rub"] for row in rows), 2), unit="rub"),
        ],
        "quality": {"complete": False, "note": "Атрибуция заявки — текущий ответственный; история переводов показана отдельно."},
    }


def _app_key(row: dict[str, Any]) -> str:
    return str(row.get("request_key") or row.get("attempt_id") or row.get("event_id") or "")


def marketing_analytics(st, *, date_from=None, date_to=None, timezone_name=None,
                        campaign_id: str | None = None) -> dict:
    start, end, tz = owner_period(date_from, date_to, timezone_name)
    campaigns = [
        row for row in getattr(st, "owner_campaigns", []) or []
        if not campaign_id or campaign_id in {"all", row.get("id")}
    ]
    stats = [
        row for row in getattr(st, "owner_ad_stats", []) or []
        if row.get("state") != "rejected"
        and in_period(row.get("actual_at") or row.get("date") or row.get("created_at"), start, end)
        and (not campaign_id or campaign_id == "all" or row.get("campaign_id") == campaign_id)
    ]
    clicks = [
        row for row in getattr(st, "owner_ad_clicks", []) or []
        if in_period(row.get("occurred_at"), start, end)
        and (not campaign_id or campaign_id == "all" or row.get("campaign_id") == campaign_id)
    ]
    events = [
        row for row in getattr(st, "owner_events", []) or []
        if in_period(row.get("occurred_at"), start, end)
        and not row.get("is_test")
        and (not campaign_id or campaign_id == "all" or row.get("campaign_id") == campaign_id)
    ]
    starts = [row for row in events if row.get("event_name") == "bot_started"]
    submitted = [row for row in events if row.get("event_name") == "application_submitted"]
    apps = [
        app for app in _apps_created(st, start, end)
        if _app_source(app).get("campaign_id")
        and (not campaign_id or campaign_id == "all" or _app_source(app).get("campaign_id") == campaign_id)
    ]
    paid_apps = [app for app in apps if _first_paid_at(st, app)]
    rows = []
    for campaign in campaigns:
        cid = campaign["id"]
        cs = [row for row in stats if row.get("campaign_id") == cid]
        cc = [row for row in clicks if row.get("campaign_id") == cid]
        ce = [row for row in events if row.get("campaign_id") == cid]
        ca = [app for app in apps if _app_source(app).get("campaign_id") == cid]
        cpaid = [app for app in ca if _first_paid_at(st, app)]
        impressions = sum(int(row.get("value") or 0) for row in cs if row.get("metric") == "impressions")
        platform_clicks = sum(int(row.get("value") or 0) for row in cs if row.get("metric") == "platform_clicks")
        spend = sum(
            int(row.get("amount_kopecks") or int(round(float(row.get("value") or 0) * 100)))
            for row in cs if row.get("metric") == "spend"
        )
        tracked = len({row.get("id") for row in cc if row.get("classification") == "eligible"})
        matched = len({row.get("id") for row in cc if row.get("matched_start_event_id")})
        unique_starts = len({row.get("visitor_id") for row in ce if row.get("event_name") == "bot_started" and row.get("visitor_id")})
        event_submits = len({row.get("request_key") or row.get("event_id") for row in ce if row.get("event_name") == "application_submitted"})
        submits = len(ca) if ca else event_submits
        receipts = sum(_paid_kopecks(app) for app in cpaid)
        refunds = sum(
            int(round(float((_order(st, app).refund or {}).get("amount_rub") or 0) * 100))
            for app in cpaid
            if _order(st, app) and _order(st, app).refund and _order(st, app).refund.get("status") == "paid"
        )
        direct = sum(_order_accrued_kopecks(st, app) for app in cpaid)
        paid_orders = {_order(st, app).id for app in cpaid if _order(st, app)}
        manager_cost = sum(
            int(row.get("amount_kopecks") or 0)
            for row in getattr(st, "owner_accruals", []) or []
            if row.get("order_id") in paid_orders and row.get("state") != "reversed"
        )
        net = receipts - refunds
        margin_before_ads = net - direct - manager_cost
        rows.append({
            **{key: campaign.get(key) for key in ("id", "name", "platform", "channel", "state", "starts_on", "ends_on")},
            "impressions": impressions or None, "platform_clicks": platform_clicks or None,
            "tracked_clicks": tracked, "matched_clicks": matched, "unique_starts": unique_starts,
            "submitted": submits, "paid_orders": len(cpaid), "receipts_rub": money_rub(receipts),
            "refunds_rub": money_rub(refunds), "spend_rub": money_rub(spend),
            "ctr": percent(platform_clicks, impressions) if impressions else None,
            "click_start": percent(matched, tracked) if tracked else None,
            "click_paid": percent(len(cpaid), tracked) if tracked else None,
            "cpc": round(spend / platform_clicks / 100, 2) if platform_clicks and spend else None,
            "cpl": round(spend / submits / 100, 2) if submits and spend else None,
            "cpa": round(spend / len(cpaid) / 100, 2) if cpaid and spend else None,
            "gross_roas": percent(receipts, spend) if spend else None,
            "net_roas": percent(net, spend) if spend else None,
            "romi": percent(margin_before_ads - spend, spend) if spend else None,
            "margin_after_ads_rub": money_rub(margin_before_ads - spend) if spend else None,
            "quality": "complete" if tracked or impressions else "partial",
        })
    total_spend = sum(int(round(float(row.get("spend_rub") or 0) * 100)) for row in rows)
    total_receipts = sum(int(round(float(row.get("receipts_rub") or 0) * 100)) for row in rows)
    return {
        "period": {"from": start.isoformat(), "to_exclusive": end.isoformat(), "timezone": tz},
        "rows": rows,
        "campaigns": campaigns,
        "funnel": [
            {"id": "tracked", "label": "Отслеживаемые переходы",
             "value": len({row.get("id") for row in clicks if row.get("classification") == "eligible"})},
            {"id": "matched", "label": "Сопоставленные запуски",
             "value": len({row.get("id") for row in clicks if row.get("matched_start_event_id")})},
            {"id": "starts", "label": "Все запуски", "value": len(starts)},
            {"id": "unique_starts", "label": "Уникальные запуски",
             "value": len({row.get("visitor_id") for row in starts if row.get("visitor_id")})},
            {"id": "submitted", "label": "Отправлено заявок",
             "value": len({_app_key(row) for row in submitted}) if submitted else len(apps)},
            {"id": "paid", "label": "Оплаченные заказы", "value": len(paid_apps)},
        ],
        "metrics": [
            metric("ad_spend", "Фактический расход", money_rub(total_spend), unit="rub"),
            metric("attributed_receipts", "Поступления по метке", money_rub(total_receipts), unit="rub"),
            metric("gross_roas", "Gross ROAS", percent(total_receipts, total_spend), unit="percent",
                   numerator=total_receipts, denominator=total_spend),
        ],
        "quality": {
            "complete": bool(stats or clicks),
            "note": "Клики площадки, redirect-переходы и запуски не объединяются в один счётчик.",
            "data_from": min((str(row.get("occurred_at")) for row in clicks + stats), default=None),
        },
    }


def _events(st, start, end) -> list[dict[str, Any]]:
    return [
        row for row in getattr(st, "owner_events", []) or []
        if in_period(row.get("occurred_at"), start, end) and not row.get("is_test")
    ]


def product_analytics(st, *, date_from=None, date_to=None, timezone_name=None) -> dict:
    start, end, tz = owner_period(date_from, date_to, timezone_name)
    events = _events(st, start, end)
    telemetry = [row for row in events if row.get("origin") == "miniapp"]
    submissions = [
        row for row in events
        if row.get("origin") == "domain" and row.get("event_name") == "application_submitted"
    ]
    attempts: dict[str, dict[str, Any]] = {}

    def attempt_row(attempt_id: str, row: dict[str, Any]) -> dict[str, Any]:
        return attempts.setdefault(attempt_id, {
            "attempt_id": attempt_id, "visitor_id": row.get("visitor_id"),
            "version": row.get("ui_version"), "started": False, "category": False,
            "step": False, "submitted": False, "cancelled": False,
        })

    for row in telemetry:
        attempt = row.get("attempt_id")
        if not attempt:
            continue
        item = attempt_row(attempt, row)
        name = row.get("event_name")
        if name == "application_started":
            item["started"] = True
        elif name == "category_selected":
            item["category"] = True
        elif name == "form_step_completed":
            item["step"] = True
        elif name == "application_cancelled":
            item["cancelled"] = True
        elif name == "application_submitted":
            item["submitted"] = True
    # application_submitted is an authoritative CRM domain event. Its request_key
    # is the draft/application id, which is also the attempt id used by the bot.
    for row in submissions:
        attempt = row.get("attempt_id") or row.get("request_key")
        if not attempt:
            continue
        item = attempt_row(str(attempt), row)
        item["submitted"] = True
        item["started"] = True
    funnel = [
        {"id": "started", "label": "Начали форму", "value": len(attempts)},
        {"id": "category", "label": "Выбрали категорию", "value": sum(row["category"] for row in attempts.values())},
        {"id": "step", "label": "Прошли обязательные шаги", "value": sum(row["step"] for row in attempts.values())},
        {"id": "submitted", "label": "Отправили заявку", "value": sum(row["submitted"] for row in attempts.values())},
        {"id": "cancelled", "label": "Явно отменили", "value": sum(row["cancelled"] for row in attempts.values())},
    ]
    button_rows: dict[str, dict[str, Any]] = defaultdict(lambda: {
        "action_id": "", "started": 0, "success": 0, "failed": 0, "retry": 0,
        "visitors": set(),
    })
    for row in telemetry:
        action = row.get("action_id") or row.get("screen_id")
        name = row.get("event_name")
        if not action or not name.startswith("action_"):
            continue
        item = button_rows[action]
        item["action_id"] = action
        item["visitors"].add(row.get("visitor_id"))
        if name == "action_started":
            item["started"] += 1
        elif name == "action_succeeded":
            item["success"] += 1
        elif name == "action_failed":
            item["failed"] += 1
    buttons = []
    for item in button_rows.values():
        terminal = item["success"] + item["failed"]
        buttons.append({
            "action_id": item["action_id"], "started": item["started"],
            "success": item["success"], "failed": item["failed"],
            "unique_visitors": len(item["visitors"]),
            "failure_rate": percent(item["failed"], terminal),
        })
    error_rows: dict[str, dict[str, Any]] = defaultdict(lambda: {"code": "", "count": 0, "visitors": set()})
    for row in telemetry:
        if row.get("event_name") not in {"action_failed", "form_validation_error", "file_upload_failed", "frontend_error"}:
            continue
        code = str((row.get("properties") or {}).get("error_code") or row.get("event_name"))
        item = error_rows[code]
        item["code"] = code
        item["count"] += 1
        item["visitors"].add(row.get("visitor_id"))
    platform_rows: dict[str, int] = defaultdict(int)
    for row in telemetry:
        platform = (row.get("properties") or {}).get("platform") or "unknown"
        platform_rows[str(platform)] += 1
    version_rows: dict[str, dict[str, int]] = defaultdict(lambda: {"events": 0, "errors": 0, "submitted": 0})
    for row in telemetry:
        version = row.get("ui_version") or "unknown"
        version_rows[version]["events"] += 1
        if row.get("event_name") in {"action_failed", "frontend_error", "file_upload_failed"}:
            version_rows[version]["errors"] += 1
        if row.get("event_name") == "application_submitted":
            version_rows[version]["submitted"] += 1
    feedback = [row for row in telemetry if row.get("event_name") == "feedback_submitted"]
    ratings = [
        float((row.get("properties") or {}).get("rating"))
        for row in feedback
        if str((row.get("properties") or {}).get("rating", "")).replace(".", "", 1).isdigit()
    ]
    durations = [
        float((row.get("properties") or {}).get("duration_ms"))
        for row in telemetry if row.get("event_name") == "performance_measured"
        and (row.get("properties") or {}).get("duration_ms") is not None
    ]
    return {
        "period": {"from": start.isoformat(), "to_exclusive": end.isoformat(), "timezone": tz},
        "tabs": ["funnel", "buttons", "paths", "errors", "time", "devices", "feedback", "versions"],
        "funnel": funnel,
        "buttons": buttons,
        "errors": [
            {"code": row["code"], "count": row["count"], "visitors": len(row["visitors"])}
            for row in sorted(error_rows.values(), key=lambda item: item["count"], reverse=True)
        ],
        "devices": [{"platform": key, "events": value} for key, value in sorted(platform_rows.items())],
        "versions": [{"version": key, **value} for key, value in sorted(version_rows.items())],
        "feedback": {
            "prompted": sum(1 for row in telemetry if row.get("event_name") == "feedback_prompted"),
            "answered": len(feedback),
            "positive": sum(1 for value in ratings if value >= 4),
            "csat": percent(sum(1 for value in ratings if value >= 4), len(ratings)),
        },
        "time": {
            "samples": len(durations), "p50_ms": _percentile(durations, 0.5),
            "p90_ms": _percentile(durations, 0.9),
        },
        "paths": _paths(telemetry),
        "quality": {
            "complete": bool(telemetry or submissions), "event_count": len(telemetry),
            "submitted_count": len(submissions),
            "data_from": min((row.get("occurred_at") for row in telemetry), default=None),
            "note": "Нет событий — нет данных, а не нулевая конверсия.",
        },
    }


def _paths(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    transitions: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    last_by_session: dict[str, str] = {}
    for row in sorted(events, key=lambda item: str(item.get("occurred_at") or "")):
        if row.get("event_name") != "screen_opened" or not row.get("session_id"):
            continue
        session = str(row["session_id"])
        screen = str(row.get("screen_id") or "unknown")
        previous = last_by_session.get(session)
        if previous:
            transitions[previous][screen] += 1
        last_by_session[session] = screen
    rows = [
        {"from": source, "to": target, "count": count}
        for source, targets in transitions.items() for target, count in targets.items()
    ]
    rows.sort(key=lambda item: item["count"], reverse=True)
    return rows[:20]


def repeat_analytics(st, *, date_from=None, date_to=None, timezone_name=None) -> dict:
    start, end, tz = owner_period(date_from, date_to, timezone_name)
    paid_history: dict[int, list[tuple[datetime, Any]]] = defaultdict(list)
    for app in st.applications.values():
        paid_at = parse_dt(_first_paid_at(st, app))
        if paid_at:
            paid_history[app.customer_telegram_id].append((paid_at, app))
    for customer in paid_history:
        paid_history[customer].sort(key=lambda item: item[0])
    period_payers = {
        customer: [item for item in rows if start <= item[0] < end]
        for customer, rows in paid_history.items()
    }
    period_payers = {customer: rows for customer, rows in period_payers.items() if rows}
    new_payers = returning_payers = paid_orders = repeat_orders = 0
    intervals: list[float] = []
    cohort_ltv: list[int] = []
    matured = repeated_d30 = 0
    for customer, rows in period_payers.items():
        first_ever = paid_history[customer][0][0]
        if start <= first_ever < end:
            new_payers += 1
        else:
            returning_payers += 1
        paid_orders += len(rows)
        repeat_orders += max(0, len(rows) - 1)
        cohort_ltv.append(sum(_paid_kopecks(app) for _, app in rows))
        for previous, current in zip(rows, rows[1:]):
            intervals.append((current[0] - previous[0]).total_seconds() / 86400)
        first_in_period = rows[0]
        if first_in_period[0] + timedelta(days=30) <= datetime.now(first_in_period[0].tzinfo):
            matured += 1
            second = next((item for item in rows if item[0] > first_in_period[0]), None)
            if second and (second[0] - first_in_period[0]) <= timedelta(days=30):
                repeated_d30 += 1
    return {
        "period": {"from": start.isoformat(), "to_exclusive": end.isoformat(), "timezone": tz},
        "metrics": [
            metric("unique_payers", "Уникальные платящие", len(period_payers)),
            metric("new_payers", "Впервые наблюдаемые платящие", new_payers, quality="partial",
                   quality_reason="first_observed_history"),
            metric("returning_payers", "Вернувшиеся платящие", returning_payers),
            metric("paid_orders", "Оплаченные заказы", paid_orders),
            metric("repeat_orders", "Повторные оплаченные заказы", repeat_orders),
            metric("repeat_share", "Доля повторных заказов", percent(repeat_orders, paid_orders),
                   unit="percent", numerator=repeat_orders, denominator=paid_orders),
            metric("returning_share", "Доля вернувшихся платящих", percent(returning_payers, len(period_payers)),
                   unit="percent", numerator=returning_payers, denominator=len(period_payers)),
            metric("orders_per_payer", "Заказов на платящего",
                   round(paid_orders / len(period_payers), 2) if period_payers else None, unit="ratio"),
            metric("repeat_d30", "Повторная покупка в D30", percent(repeated_d30, matured),
                   unit="percent", numerator=repeated_d30, denominator=matured, sample_size=matured,
                   quality="partial" if matured < 30 else "complete"),
            metric("avg_days_between_orders", "Средний интервал между заказами",
                   round(sum(intervals) / len(intervals), 1) if intervals else None, unit="days",
                   sample_size=len(intervals)),
            metric("observed_ltv", "Наблюдаемый доход на платящего",
                   round(money_rub(sum(cohort_ltv)) / len(period_payers), 2) if period_payers else None,
                   unit="rub", sample_size=len(period_payers),
                   quality="partial", quality_reason="observed_window_only"),
        ],
        "quality": {
            "history": "only known CRM history",
            "note": "Новый платящий определён по первой подтверждённой оплате за известную историю; прогноз LTV отсутствует.",
        },
    }


def seasonality_analytics(st, *, date_from=None, date_to=None, timezone_name=None) -> dict:
    start, end, tz = owner_period(date_from, date_to, timezone_name)
    days: dict[str, dict[str, Any]] = defaultdict(lambda: {
        "date": "", "applications": 0, "paid_orders": 0, "completed": 0,
        "receipts_kopecks": 0, "refunds_kopecks": 0,
    })
    for app in _apps_created(st, start, end):
        day = _local_day(app.created_at, tz)
        days[day]["date"] = day
        days[day]["applications"] += 1
        if _first_paid_at(st, app):
            days[day]["paid_orders"] += 1
            days[day]["receipts_kopecks"] += _paid_kopecks(app)
            if _completed(st, app):
                days[day]["completed"] += 1
            order = _order(st, app)
            if order and order.refund and order.refund.get("status") == "paid":
                days[day]["refunds_kopecks"] += int(round(float(order.refund.get("amount_rub") or 0) * 100))
    rows = []
    for _day, row in sorted(days.items()):
        rows.append({
            **row,
            "receipts_rub": money_rub(row["receipts_kopecks"]),
            "refunds_rub": money_rub(row["refunds_kopecks"]),
        })
    return {
        "period": {"from": start.isoformat(), "to_exclusive": end.isoformat(), "timezone": tz},
        "rows": rows,
        "metrics": [
            metric("days", "Дней с активностью", len(rows)),
            metric("daily_applications", "Заявок в день",
                   round(sum(row["applications"] for row in rows) / len(rows), 2) if rows else None,
                   unit="ratio", sample_size=len(rows)),
        ],
        "quality": {"complete": bool(rows), "timezone": tz, "note": "Неполные календарные дни не экстраполируются."},
    }


def overview(st, *, date_from=None, date_to=None, timezone_name=None) -> dict:
    start, end, tz = owner_period(date_from, date_to, timezone_name)
    sales = sales_analytics(st, date_from=date_from, date_to=date_to, timezone_name=timezone_name)
    finance = finance_summary(st, date_from=date_from, date_to=date_to, timezone_name=timezone_name)
    obligations = finance_obligations(st)
    from zoneinfo import ZoneInfo

    zone = ZoneInfo(tz)
    today_local = datetime.now(zone).date()
    today_start = datetime.combine(today_local, datetime.min.time(), tzinfo=zone).astimezone(timezone.utc)
    today_end = today_start + timedelta(days=1)
    receipts_today = sum(
        row["amount_kopecks"]
        for row in _payment_operations(st)
        if row["type"] == "customer_receipt"
        and (paid_at := parse_dt(row.get("actual_at")))
        and today_start <= paid_at < today_end
    )
    active_orders = [
        order for order in st.orders.values()
        if order.status not in {"closed", "cancelled"}
    ]
    free_apps = [
        app for app in st.applications.values()
        if app.status == "awaiting_price" and not _manager_of(app)
    ]
    verify = sum(1 for task in st.work_tasks.values() if task.task_type == "payment_verify" and task.status in {"queued", "claimed"})
    overdue = [
        order for order in active_orders
        if parse_dt(order.deadline_at) and parse_dt(order.deadline_at) < datetime.now(timezone.utc)
    ]
    failed_reports = [row for row in getattr(st, "owner_reports", []) or [] if row.get("state") == "failed"]
    signals: list[dict[str, Any]] = []
    if free_apps:
        signals.append({"type": "unassigned", "severity": "warning", "title": "Свободные заявки",
                        "text": f"{len(free_apps)} заявок без ответственного", "action": "operations"})
    if overdue:
        signals.append({"type": "late", "severity": "critical", "title": "Просроченные заказы",
                        "text": f"{len(overdue)} заказов с истёкшим сроком", "action": "operations"})
    if verify:
        signals.append({"type": "finance", "severity": "warning", "title": "Проверка оплат",
                        "text": f"{verify} чеков ожидают решения", "action": "finance"})
    if obligations["totals"]["outgoing_kopecks"]:
        signals.append({"type": "finance", "severity": "info", "title": "Исходящие обязательства",
                        "text": f"{obligations['totals']['outgoing_rub']:.2f} ₽ известных выплат", "action": "finance"})
    if failed_reports:
        signals.append({"type": "system", "severity": "critical", "title": "Ошибки отчётов",
                        "text": f"{len(failed_reports)} отчётов завершились ошибкой", "action": "reports"})
    metrics = sales["metrics"][:4] + [
        metric("active_orders", "Активные заказы", len(active_orders), sample_size=len(active_orders)),
        metric("free_requests", "Свободные заявки", len(free_apps), sample_size=len(free_apps)),
        metric("receipts_today", "Поступления сегодня", money_rub(receipts_today), unit="rub"),
        metric("executor_due", "Ожидают выплаты исполнителям",
               money_rub(obligations["totals"]["outgoing_kopecks"]), unit="rub"),
    ]
    return {
        "period": {"from": start.isoformat(), "to_exclusive": end.isoformat(), "timezone": tz},
        "metrics": metrics,
        "finance": finance,
        "sales": sales,
        "obligations": obligations,
        "signals": signals,
        "counts": {
            "active_orders": len(active_orders), "free_requests": len(free_apps),
            "verify": verify, "overdue": len(overdue), "failed_reports": len(failed_reports),
            "alerts": len(signals),
        },
        "as_of": now_iso(),
    }
