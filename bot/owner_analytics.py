"""Owner analytics and finance projections built on authoritative CRM objects."""

from __future__ import annotations

from bot.domain_statuses import ApplicationStatus, OrderStatus, TERMINAL_STATUSES

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from bot.owner_events import events_for_period, internal_telegram_ids, internal_visitor_keys, visitor_key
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
    settings_document,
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
    if app.first_paid_at or app.status in {ApplicationStatus.IN_PROGRESS, ApplicationStatus.CLOSED}:
        return int(round(float(app.price_rub or 0) * 100))
    return 0


def _first_paid_at(st, app) -> str | None:
    stages = _paid_stages(app)
    if stages:
        return min((stage.get("paid_at") for stage in stages), default=None)
    if app.first_paid_at:
        return app.first_paid_at
    order = _order(st, app)
    if order and (app.status in {ApplicationStatus.IN_PROGRESS, ApplicationStatus.CLOSED} or order.status not in {OrderStatus.AWAITING_EXECUTOR, OrderStatus.CANCELLED}):
        return order.created_at
    return None


def _submitted(app) -> bool:
    return app.status != "draft"


def _completed(st, app) -> bool:
    order = _order(st, app)
    return bool(order and order.status == OrderStatus.CLOSED)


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
            if app.status in {ApplicationStatus.CLOSED, ApplicationStatus.CANCELLED, "refunded"}:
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
        if not app.payment_stages and app.status == ApplicationStatus.AWAITING_PAYMENT and app.price_rub:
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
        if order and order.executor_telegram_id and order.status in {OrderStatus.PAYOUT_PENDING, OrderStatus.CLOSED}:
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
                group["completed"] += 1 if order.status == OrderStatus.CLOSED else 0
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
            "active_now": len([app for app in owned if app.status not in TERMINAL_STATUSES]),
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


def _is_test_row(row: dict[str, Any]) -> bool:
    return bool(row.get("is_test")) or str(row.get("actor_role") or "") in {
        "manager", "administrator", "superuser", "executor",
    }


def _person_key(st, telegram_id: int | None, internal: set[int] | None = None) -> str | None:
    if not telegram_id:
        return None
    if internal is not None and int(telegram_id) in internal:
        return None
    try:
        return visitor_key(int(telegram_id))
    except RuntimeError:
        # Analytics still needs a stable count in a non-telemetry environment;
        # this key is never returned to the UI or reports.
        return f"legacy:{int(telegram_id)}"


def _payment_rows(st, app) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if app.payment_stages:
        for index, stage in enumerate(app.payment_stages or []):
            paid_at = stage.get("paid_at")
            if not paid_at:
                continue
            rows.append({
                "paid_at": paid_at, "amount_kopecks": _stage_amount_kopecks(stage),
                "index": index,
            })
        return rows
    paid_at = _first_paid_at(st, app)
    if paid_at:
        rows.append({"paid_at": paid_at, "amount_kopecks": _paid_kopecks(app), "index": 0})
    return rows


def _refund_rows(st, app) -> list[dict[str, Any]]:
    order = _order(st, app)
    refund = (order.refund if order else None) or {}
    if refund.get("status") != "paid" or not refund.get("paid_at"):
        return []
    return [{
        "paid_at": refund.get("paid_at"),
        "amount_kopecks": int(round(float(refund.get("amount_rub") or 0) * 100)),
    }]


def _first_payment_by_customer(st) -> dict[int, Any]:
    result: dict[int, Any] = {}
    for app in st.applications.values():
        paid_at = parse_dt(_first_paid_at(st, app))
        if not paid_at:
            continue
        current = result.get(app.customer_telegram_id)
        if current is None or paid_at < current:
            result[app.customer_telegram_id] = paid_at
    return result


def _source_anchor(st, app, source: dict[str, Any], clicks: dict[str, dict[str, Any]],
                   starts_by_visitor: dict[tuple[str, str], list[Any]]) -> Any:
    values = [parse_dt(app.created_at), parse_dt(source.get("captured_at"))]
    click = clicks.get(str(source.get("click_id") or ""))
    if click:
        values.append(parse_dt(click.get("occurred_at")))
    visitor = _person_key(st, app.customer_telegram_id)
    campaign_id = str(source.get("campaign_id") or "")
    if visitor and campaign_id:
        values.extend(starts_by_visitor.get((visitor, campaign_id), []))
    valid = [value for value in values if value]
    return min(valid) if valid else parse_dt(app.created_at)


def _has_tracking(st, campaign_id: str) -> bool:
    if any(row.get("campaign_id") == campaign_id
           for row in getattr(st, "owner_campaign_links", []) or []):
        return True
    if any(row.get("campaign_id") == campaign_id
           for row in getattr(st, "owner_ad_stats", []) or []):
        return True
    return any(row.get("campaign_id") == campaign_id
               for row in getattr(st, "owner_ad_clicks", []) or [])


def _campaign_scope(
    st,
    campaign: dict[str, Any],
    *,
    stats: list[dict[str, Any]],
    clicks: list[dict[str, Any]],
    events: list[dict[str, Any]],
    apps_all: list[Any],
    apps_period: list[Any],
) -> dict[str, Any]:
    cid = str(campaign.get("id"))
    return {
        "cid": cid,
        "stats": [row for row in stats if row.get("campaign_id") == cid],
        "clicks": [row for row in clicks if row.get("campaign_id") == cid],
        "events": [row for row in events if row.get("campaign_id") == cid],
        "apps_all": [
            app for app in apps_all if str(_app_source(app).get("campaign_id")) == cid
        ],
        "apps_period": [
            app
            for app in apps_period
            if str(_app_source(app).get("campaign_id")) == cid
        ],
        "tracking_available": _has_tracking(st, cid),
    }


def _campaign_submitted(
    st, ca_period: list[Any], *, internal: set[int], tracking_available: bool
) -> dict[str, Any]:
    submitted_apps = [app for app in ca_period if _submitted(app)]
    submitted_people_keys = {
        key
        for key in (
            _person_key(st, app.customer_telegram_id, internal)
            for app in submitted_apps
        )
        if key
    }
    return {
        "submitted_people_keys": submitted_people_keys,
        "submitted_people": (
            len(submitted_people_keys)
            if tracking_available or submitted_apps
            else None
        ),
        "submitted": (
            len(submitted_apps) if tracking_available or submitted_apps else None
        ),
    }


def _campaign_reach(
    st, scope: dict[str, Any], *, internal: set[int]
) -> dict[str, Any]:
    cs = scope["stats"]
    cc = scope["clicks"]
    ce = scope["events"]
    ca_period = scope["apps_period"]
    tracking_available = scope["tracking_available"]
    impressions_rows = [row for row in cs if row.get("metric") == "impressions"]
    platform_click_rows = [row for row in cs if row.get("metric") == "platform_clicks"]
    spend_rows = [row for row in cs if row.get("metric") == "spend"]
    impressions = (
        sum(int(row.get("value") or 0) for row in impressions_rows)
        if impressions_rows
        else None
    )
    platform_clicks = (
        sum(int(row.get("value") or 0) for row in platform_click_rows)
        if platform_click_rows
        else None
    )
    spend_kopecks = sum(
        int(
            row.get("amount_kopecks")
            or int(round(float(row.get("value") or 0) * 100))
        )
        for row in spend_rows
    )
    tracked_ids = {
        str(row.get("id"))
        for row in cc
        if row.get("classification") == "eligible" and not _is_test_row(row)
    }
    tracked = len(tracked_ids) if tracking_available else None
    matched = (
        len(
            {
                str(row.get("id"))
                for row in cc
                if row.get("matched_start_event_id")
                and str(row.get("id")) in tracked_ids
            }
        )
        if tracking_available
        else None
    )
    start_rows = [
        row
        for row in ce
        if row.get("event_name") == "bot_started" and not _is_test_row(row)
    ]
    unique_start_keys = {
        str(row.get("visitor_id")) for row in start_rows if row.get("visitor_id")
    }
    unique_starts = len(unique_start_keys) if tracking_available else None
    submitted_data = _campaign_submitted(
        st,
        ca_period,
        internal=internal,
        tracking_available=tracking_available,
    )
    return {
        "impressions": impressions,
        "platform_clicks": platform_clicks,
        "spend_rows": spend_rows,
        "spend_kopecks": spend_kopecks,
        "tracked_ids": tracked_ids,
        "tracked": tracked,
        "matched": matched,
        "unique_start_keys": unique_start_keys,
        "unique_starts": unique_starts,
        **submitted_data,
    }



def _campaign_actual(
    st,
    ca_all: list[Any],
    *,
    internal: set[int],
    first_payments: dict[int, Any],
    tracking_available: bool,
    stats: list[dict[str, Any]],
    start,
    end,
) -> dict[str, Any]:
    actual_rows: list[dict[str, Any]] = []
    actual_order_keys: set[str] = set()
    actual_payer_keys: set[str] = set()
    actual_payer_customers: set[int] = set()
    for app in ca_all:
        person = _person_key(st, app.customer_telegram_id, internal)
        order = _order(st, app)
        order_key = str(order.id) if order else f"app:{app.id}"
        for row in _payment_rows(st, app):
            if not in_period(row.get("paid_at"), start, end):
                continue
            actual_rows.append(row)
            actual_order_keys.add(order_key)
            if person:
                actual_payer_keys.add(person)
            actual_payer_customers.add(app.customer_telegram_id)
    receipts_kopecks = sum(int(row.get("amount_kopecks") or 0) for row in actual_rows)
    new_payers = sum(
        1
        for customer in actual_payer_customers
        if (first := first_payments.get(customer)) and start <= first < end
    )
    refunds_kopecks = sum(
        int(row.get("amount_kopecks") or 0)
        for app in ca_all
        for row in _refund_rows(st, app)
        if in_period(row.get("paid_at"), start, end)
    )
    paid_apps = [
        app
        for app in ca_all
        if any(
            in_period(row.get("paid_at"), start, end)
            for row in _payment_rows(st, app)
        )
    ]
    direct = sum(_order_accrued_kopecks(st, app) for app in paid_apps)
    manager_cost = sum(
        int(row.get("amount_kopecks") or 0)
        for row in getattr(st, "owner_accruals", []) or []
        if row.get("order_id") in actual_order_keys and row.get("state") != "reversed"
    )
    net = receipts_kopecks - refunds_kopecks
    margin_before_ads = net - direct - manager_cost
    has_actual_data = bool(tracking_available or ca_all or stats)
    actual = {
        "receipts_kopecks": receipts_kopecks,
        "receipts_rub": money_rub(receipts_kopecks) if has_actual_data else None,
        "refunds_kopecks": refunds_kopecks,
        "refunds_rub": money_rub(refunds_kopecks) if has_actual_data else None,
        "paid_orders": len(actual_order_keys) if has_actual_data else None,
        "unique_payers": len(actual_payer_keys) if has_actual_data else None,
        "new_payers": new_payers if has_actual_data else None,
    }
    return {
        "actual": actual,
        "actual_order_keys": actual_order_keys,
        "actual_payer_keys": actual_payer_keys,
        "receipts_kopecks": receipts_kopecks,
        "refunds_kopecks": refunds_kopecks,
        "net": net,
        "margin_before_ads": margin_before_ads,
        "has_actual_data": has_actual_data,
    }



def _campaign_cohort_payload(
    *,
    observation_days: int,
    unique_starts,
    submitted_people,
    submitted,
    cohort_payer_keys: set[str],
    cohort_new_payer_keys: set[str],
    cohort_order_keys: set[str],
    unique_start_keys: set[str],
    submitted_people_keys: set[str],
    cohort_receipts: int,
    cohort_refund_kopecks: int,
    matured: int,
    immature: int,
    has_actual_data: bool,
) -> dict[str, Any]:
    cohort_matched_payers = cohort_payer_keys & unique_start_keys
    return {
        "window_days": observation_days,
        "starts": unique_starts,
        "submitted_people": submitted_people,
        "submitted_applications": submitted,
        "payers": len(cohort_payer_keys) if has_actual_data else None,
        "matched_payers": len(cohort_matched_payers) if unique_start_keys else None,
        "unmatched_payers": len(cohort_payer_keys - unique_start_keys)
        if has_actual_data
        else None,
        "new_payers": len(cohort_new_payer_keys) if has_actual_data else None,
        "paid_orders": len(cohort_order_keys) if has_actual_data else None,
        "receipts_kopecks": cohort_receipts,
        "receipts_rub": money_rub(cohort_receipts) if has_actual_data else None,
        "refunds_kopecks": cohort_refund_kopecks,
        "refunds_rub": money_rub(cohort_refund_kopecks) if has_actual_data else None,
        "conversion_from_start": percent(
            len(cohort_matched_payers), len(unique_start_keys)
        )
        if unique_start_keys
        else None,
        "conversion_from_submit": percent(
            len(cohort_payer_keys), len(submitted_people_keys)
        )
        if submitted_people_keys
        else None,
        "matured": matured,
        "immature": immature,
    }



def _campaign_cohort_refunds(
    st,
    ca_period: list[Any],
    *,
    clicks_by_id: dict[str, dict[str, Any]],
    starts_by_visitor: dict[tuple[str, str], list[Any]],
    window: timedelta,
) -> int:
    return sum(
        int(row.get("amount_kopecks") or 0)
        for app in ca_period
        for row in _refund_rows(st, app)
        if (paid_at := parse_dt(row.get("paid_at")))
        and (
            anchor := _source_anchor(
                st, app, _app_source(app), clicks_by_id, starts_by_visitor
            )
        )
        and anchor <= paid_at <= anchor + window
    )


def _campaign_cohort(
    st,
    ca_period: list[Any],
    *,
    internal: set[int],
    first_payments: dict[int, Any],
    clicks_by_id: dict[str, dict[str, Any]],
    starts_by_visitor: dict[tuple[str, str], list[Any]],
    observation_days: int,
    unique_start_keys: set[str],
    unique_starts,
    submitted_people_keys: set[str],
    submitted_people,
    submitted,
    has_actual_data: bool,
) -> dict[str, Any]:
    cohort_rows: list[dict[str, Any]] = []
    cohort_order_keys, cohort_payer_keys, cohort_new_payer_keys = set(), set(), set()
    matured = immature = 0
    window = timedelta(days=observation_days)
    for app in ca_period:
        source = _app_source(app)
        anchor = _source_anchor(st, app, source, clicks_by_id, starts_by_visitor)
        if not anchor:
            immature += 1
            continue
        window_end = anchor + window
        if window_end <= now_utc():
            matured += 1
        else:
            immature += 1
        person = _person_key(st, app.customer_telegram_id, internal)
        order = _order(st, app)
        order_key = str(order.id) if order else f"app:{app.id}"
        for row in _payment_rows(st, app):
            paid_at = parse_dt(row.get("paid_at"))
            if not paid_at or paid_at < anchor or paid_at > window_end:
                continue
            cohort_rows.append(row)
            cohort_order_keys.add(order_key)
            if person:
                cohort_payer_keys.add(person)
                first = first_payments.get(app.customer_telegram_id)
                if first and anchor <= first <= window_end:
                    cohort_new_payer_keys.add(person)
    cohort_refund_kopecks = _campaign_cohort_refunds(
        st,
        ca_period,
        clicks_by_id=clicks_by_id,
        starts_by_visitor=starts_by_visitor,
        window=window,
    )
    cohort_receipts = sum(int(row.get("amount_kopecks") or 0) for row in cohort_rows)
    cohort = _campaign_cohort_payload(
        observation_days=observation_days,
        unique_starts=unique_starts,
        submitted_people=submitted_people,
        submitted=submitted,
        cohort_payer_keys=cohort_payer_keys,
        cohort_new_payer_keys=cohort_new_payer_keys,
        cohort_order_keys=cohort_order_keys,
        unique_start_keys=unique_start_keys,
        submitted_people_keys=submitted_people_keys,
        cohort_receipts=cohort_receipts,
        cohort_refund_kopecks=cohort_refund_kopecks,
        matured=matured,
        immature=immature,
        has_actual_data=has_actual_data,
    )
    return {
        "cohort": cohort,
        "cohort_payer_keys": cohort_payer_keys,
        "cohort_order_keys": cohort_order_keys,
        "cohort_new_payer_keys": cohort_new_payer_keys,
        "cohort_receipts": cohort_receipts,
        "cohort_refund_kopecks": cohort_refund_kopecks,
        "matured": matured,
        "immature": immature,
    }



def _campaign_row(
    campaign: dict[str, Any],
    *,
    reach: dict[str, Any],
    actual: dict[str, Any],
    cohort: dict[str, Any],
    cohort_data: dict[str, Any],
    observation_days: int,
    tracking_available: bool,
    stats: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        **{
            key: campaign.get(key)
            for key in (
                "id",
                "name",
                "platform",
                "channel",
                "state",
                "starts_on",
                "ends_on",
            )
        },
        "impressions": reach["impressions"],
        "platform_clicks": reach["platform_clicks"],
        "tracked_clicks": reach["tracked"],
        "matched_clicks": reach["matched"],
        "unique_starts": reach["unique_starts"],
        "submitted": reach["submitted"],
        "submitted_people": reach["submitted_people"],
        "paid_orders": actual["paid_orders"],
        "unique_payers": actual["unique_payers"],
        "new_payers": actual["new_payers"],
        "receipts_rub": actual["receipts_rub"],
        "refunds_rub": actual["refunds_rub"],
        "cohort_payers": cohort["payers"],
        "cohort_new_payers": cohort["new_payers"],
        "cohort_paid_orders": cohort["paid_orders"],
        "cohort_receipts_rub": cohort["receipts_rub"],
        "cohort_refunds_rub": cohort["refunds_rub"],
        "cohort_conversion": cohort["conversion_from_start"],
        "cohort_matured": cohort_data["matured"],
        "cohort_immature": cohort_data["immature"],
        "observation_days": observation_days,
        "start_payer": cohort["conversion_from_start"],
        "actual": actual,
        "cohort": cohort,
        "quality": (
            "complete"
            if tracking_available and stats
            else ("partial" if tracking_available or stats else "no_data")
        ),
    }


def _campaign_efficiency(
    *,
    reach: dict[str, Any],
    actual: dict[str, Any],
    cohort_data: dict[str, Any],
    actual_data: dict[str, Any],
    spend_rows: list[dict[str, Any]],
    spend_kopecks: int,
    actual_order_keys: set[str],
) -> dict[str, Any]:
    new_payers = actual["new_payers"]
    return {
        "spend_rub": money_rub(spend_kopecks) if spend_rows else None,
        "ctr": percent(
            reach["platform_clicks"] or 0, reach["impressions"] or 0
        )
        if reach["impressions"]
        else None,
        "click_start": percent(reach["matched"] or 0, reach["tracked"] or 0)
        if reach["tracked"]
        else None,
        "cpc": round(spend_kopecks / reach["platform_clicks"] / 100, 2)
        if reach["platform_clicks"] and spend_kopecks
        else None,
        "cpl": round(spend_kopecks / reach["submitted_people"] / 100, 2)
        if reach["submitted_people"] and spend_rows
        else None,
        "cpa": round(spend_kopecks / len(actual_order_keys) / 100, 2)
        if actual_order_keys and spend_rows
        else None,
        "cac_rub": round(spend_kopecks / new_payers / 100, 2)
        if new_payers and spend_rows
        else None,
        "cohort_cac_rub": round(
            spend_kopecks / len(cohort_data["cohort_new_payer_keys"]) / 100, 2
        )
        if cohort_data["cohort_new_payer_keys"] and spend_rows
        else None,
        "gross_roas": percent(actual_data["receipts_kopecks"], spend_kopecks)
        if spend_kopecks
        else None,
        "cohort_roas": percent(cohort_data["cohort_receipts"], spend_kopecks)
        if spend_kopecks
        else None,
        "net_roas": percent(actual_data["net"], spend_kopecks)
        if spend_kopecks
        else None,
        "romi": percent(
            actual_data["margin_before_ads"] - spend_kopecks, spend_kopecks
        )
        if spend_kopecks
        else None,
        "margin_after_ads_rub": money_rub(
            actual_data["margin_before_ads"] - spend_kopecks
        )
        if spend_rows
        else None,
    }



def _marketing_campaign_row(
    st, campaign: dict[str, Any], *, stats: list[dict[str, Any]],
    clicks: list[dict[str, Any]], events: list[dict[str, Any]],
    apps_all: list[Any], apps_period: list[Any], internal: set[int],
    first_payments: dict[int, Any], clicks_by_id: dict[str, dict[str, Any]],
    starts_by_visitor: dict[tuple[str, str], list[Any]],
    observation_days: int, start, end,
) -> tuple[dict[str, Any], dict[str, set[str]]]:
    scope = _campaign_scope(
        st,
        campaign,
        stats=stats,
        clicks=clicks,
        events=events,
        apps_all=apps_all,
        apps_period=apps_period,
    )
    reach = _campaign_reach(st, scope, internal=internal)
    actual_data = _campaign_actual(
        st,
        scope["apps_all"],
        internal=internal,
        first_payments=first_payments,
        tracking_available=scope["tracking_available"],
        stats=scope["stats"],
        start=start,
        end=end,
    )
    actual = actual_data["actual"]
    cohort_data = _campaign_cohort(
        st,
        scope["apps_period"],
        internal=internal,
        first_payments=first_payments,
        clicks_by_id=clicks_by_id,
        starts_by_visitor=starts_by_visitor,
        observation_days=observation_days,
        unique_start_keys=reach["unique_start_keys"],
        unique_starts=reach["unique_starts"],
        submitted_people_keys=reach["submitted_people_keys"],
        submitted_people=reach["submitted_people"],
        submitted=reach["submitted"],
        has_actual_data=actual_data["has_actual_data"],
    )
    cohort = cohort_data["cohort"]
    spend_rows = reach["spend_rows"]
    spend_kopecks = reach["spend_kopecks"]
    actual_order_keys = actual_data["actual_order_keys"]
    row = {
        **_campaign_row(
            campaign,
            reach=reach,
            actual=actual,
            cohort=cohort,
            cohort_data=cohort_data,
            observation_days=observation_days,
            tracking_available=scope["tracking_available"],
            stats=scope["stats"],
        ),
        **_campaign_efficiency(
            reach=reach,
            actual=actual,
            cohort_data=cohort_data,
            actual_data=actual_data,
            spend_rows=spend_rows,
            spend_kopecks=spend_kopecks,
            actual_order_keys=actual_order_keys,
        ),
    }
    payload = {
        "click_ids": reach["tracked_ids"],
        "start_keys": reach["unique_start_keys"],
        "submit_keys": reach["submitted_people_keys"],
        "actual_payer_keys": actual_data["actual_payer_keys"],
        "actual_order_keys": actual_order_keys,
        "cohort_payer_keys": cohort_data["cohort_payer_keys"],
        "cohort_order_keys": cohort_data["cohort_order_keys"],
    }
    return row, payload


def _marketing_starts_by_visitor(
    events: list[dict[str, Any]],
) -> dict[tuple[str, str], list[Any]]:
    starts_by_visitor: dict[tuple[str, str], list[Any]] = defaultdict(list)
    for row in events:
        if row.get("event_name") != "bot_started" or not row.get("visitor_id"):
            continue
        key = (str(row["visitor_id"]), str(row.get("campaign_id") or ""))
        occurred = parse_dt(row.get("occurred_at"))
        if occurred:
            starts_by_visitor[key].append(occurred)
    return starts_by_visitor



def _marketing_inputs(st, start, end, campaign_id: str | None) -> dict[str, Any]:
    policy = settings_document(st)
    observation_days = int(policy.get("observation_days") or 30)
    campaigns = [
        row
        for row in getattr(st, "owner_campaigns", []) or []
        if not campaign_id or campaign_id in {"all", row.get("id")}
    ]
    stats = [
        row
        for row in getattr(st, "owner_ad_stats", []) or []
        if row.get("state") != "rejected"
        and not row.get("is_test")
        and in_period(
            row.get("actual_at") or row.get("date") or row.get("created_at"),
            start,
            end,
        )
        and (
            not campaign_id
            or campaign_id == "all"
            or row.get("campaign_id") == campaign_id
        )
    ]
    clicks_all = list(getattr(st, "owner_ad_clicks", []) or [])
    clicks = [
        row
        for row in clicks_all
        if in_period(row.get("occurred_at"), start, end)
        and not _is_test_row(row)
        and (
            not campaign_id
            or campaign_id == "all"
            or row.get("campaign_id") == campaign_id
        )
    ]
    internal = internal_telegram_ids(st)
    internal_visitors = internal_visitor_keys(st)
    events = [
        row
        for row in events_for_period(st, start, end)
        if not _is_test_row(row)
        and str(row.get("visitor_id") or "") not in internal_visitors
        and (
            not campaign_id
            or campaign_id == "all"
            or row.get("campaign_id") == campaign_id
        )
    ]
    all_apps = list(st.applications.values())
    apps_all = [
        app
        for app in all_apps
        if _app_source(app).get("campaign_id")
        and app.customer_telegram_id not in internal
        and (
            not campaign_id
            or campaign_id == "all"
            or _app_source(app).get("campaign_id") == campaign_id
        )
    ]
    apps = [app for app in apps_all if in_period(app.created_at, start, end)]
    first_payments = _first_payment_by_customer(st)
    clicks_by_id = {str(row.get("id")): row for row in clicks_all}
    starts_by_visitor = _marketing_starts_by_visitor(events)
    return {
        "observation_days": observation_days,
        "campaigns": campaigns,
        "stats": stats,
        "clicks": clicks,
        "events": events,
        "apps_all": apps_all,
        "apps": apps,
        "internal": internal,
        "first_payments": first_payments,
        "clicks_by_id": clicks_by_id,
        "starts_by_visitor": starts_by_visitor,
    }


def _marketing_rows(
    st, inputs: dict[str, Any], *, start, end
) -> tuple[list[dict[str, Any]], list[dict[str, set[str]]]]:
    rows: list[dict[str, Any]] = []
    payloads: list[dict[str, set[str]]] = []
    for campaign in inputs["campaigns"]:
        row, payload = _marketing_campaign_row(
            st,
            campaign,
            stats=inputs["stats"],
            clicks=inputs["clicks"],
            events=inputs["events"],
            apps_all=inputs["apps_all"],
            apps_period=inputs["apps"],
            internal=inputs["internal"],
            first_payments=inputs["first_payments"],
            clicks_by_id=inputs["clicks_by_id"],
            starts_by_visitor=inputs["starts_by_visitor"],
            observation_days=inputs["observation_days"],
            start=start,
            end=end,
        )
        rows.append(row)
        payloads.append(payload)
    return rows, payloads



def _marketing_aggregates(
    st,
    inputs: dict[str, Any],
    *,
    rows: list[dict[str, Any]],
    start_keys: set[str],
    cohort_payer_keys: set[str],
    start,
    end,
) -> dict[str, Any]:
    total_spend = sum(
        int(
            row.get("amount_kopecks")
            or int(round(float(row.get("value") or 0) * 100))
        )
        for row in inputs["stats"]
        if row.get("metric") == "spend"
    )
    spend_available = any(
        row.get("metric") == "spend" for row in inputs["stats"]
    )
    total_receipts = sum(
        int(row["actual"]["receipts_kopecks"] or 0) for row in rows
    )
    total_refunds = sum(
        int(row["actual"]["refunds_kopecks"] or 0) for row in rows
    )
    total_cohort_receipts = sum(
        int(row["cohort"]["receipts_kopecks"] or 0) for row in rows
    )
    global_actual_customers = {
        app.customer_telegram_id
        for app in inputs["apps_all"]
        if any(
            in_period(payment.get("paid_at"), start, end)
            for payment in _payment_rows(st, app)
        )
    }
    global_new_payers = sum(
        1
        for customer in global_actual_customers
        if (first := inputs["first_payments"].get(customer))
        and start <= first < end
    )
    has_tracking = any(
        _has_tracking(st, str(campaign.get("id")))
        for campaign in inputs["campaigns"]
    )
    has_attribution = bool(
        has_tracking
        or inputs["apps_all"]
        or inputs["stats"]
        or inputs["clicks"]
    )
    return {
        "total_spend": total_spend,
        "spend_available": spend_available,
        "total_receipts": total_receipts,
        "total_refunds": total_refunds,
        "total_cohort_receipts": total_cohort_receipts,
        "global_new_payers": global_new_payers,
        "has_tracking": has_tracking,
        "has_attribution": has_attribution,
        "clicks_available": bool(has_tracking or inputs["clicks"]),
        "matched_cohort_payers": cohort_payer_keys & start_keys,
    }


def _marketing_unions(
    payloads: list[dict[str, set[str]]],
) -> dict[str, set[str]]:
    def union(key: str) -> set[str]:
        return (
            set().union(*(payload[key] for payload in payloads))
            if payloads
            else set()
        )

    return {
        "click_ids": union("click_ids"),
        "start_keys": union("start_keys"),
        "submit_keys": union("submit_keys"),
        "actual_payer_keys": union("actual_payer_keys"),
        "actual_order_keys": union("actual_order_keys"),
        "cohort_payer_keys": union("cohort_payer_keys"),
        "cohort_order_keys": union("cohort_order_keys"),
    }



def _marketing_totals(
    st,
    inputs: dict[str, Any],
    *,
    rows: list[dict[str, Any]],
    payloads: list[dict[str, set[str]]],
    start,
    end,
) -> dict[str, Any]:
    unions = _marketing_unions(payloads)
    click_ids = unions["click_ids"]
    start_keys = unions["start_keys"]
    submit_keys = unions["submit_keys"]
    actual_payer_keys = unions["actual_payer_keys"]
    actual_order_keys = unions["actual_order_keys"]
    cohort_payer_keys = unions["cohort_payer_keys"]
    cohort_order_keys = unions["cohort_order_keys"]
    matched_click_ids = {
        str(row.get("id"))
        for row in inputs["clicks"]
        if row.get("matched_start_event_id")
        and str(row.get("id")) in click_ids
    }
    aggregates = _marketing_aggregates(
        st,
        inputs,
        rows=rows,
        start_keys=start_keys,
        cohort_payer_keys=cohort_payer_keys,
        start=start,
        end=end,
    )
    return {
        "click_ids": click_ids,
        "start_keys": start_keys,
        "submit_keys": submit_keys,
        "actual_payer_keys": actual_payer_keys,
        "actual_order_keys": actual_order_keys,
        "cohort_payer_keys": cohort_payer_keys,
        "cohort_order_keys": cohort_order_keys,
        "matched_click_ids": matched_click_ids,
        **aggregates,
    }


def _marketing_actual_summary(totals: dict[str, Any]) -> dict[str, Any]:
    has_attribution = totals["has_attribution"]
    return {
        "receipts_rub": money_rub(totals["total_receipts"])
        if has_attribution
        else None,
        "refunds_rub": money_rub(totals["total_refunds"])
        if has_attribution
        else None,
        "paid_orders": len(totals["actual_order_keys"])
        if has_attribution
        else None,
        "unique_payers": len(totals["actual_payer_keys"])
        if has_attribution
        else None,
        "new_payers": totals["global_new_payers"] if has_attribution else None,
    }


def _marketing_cohort_summary(
    inputs: dict[str, Any], totals: dict[str, Any]
) -> dict[str, Any]:
    has_attribution = totals["has_attribution"]
    return {
        "observation_days": inputs["observation_days"],
        "unique_starts": len(totals["start_keys"])
        if has_attribution
        else None,
        "submitted_people": len(totals["submit_keys"])
        if has_attribution
        else None,
        "payers": len(totals["cohort_payer_keys"])
        if has_attribution
        else None,
        "matched_payers": len(totals["matched_cohort_payers"])
        if totals["start_keys"]
        else None,
        "paid_orders": len(totals["cohort_order_keys"])
        if has_attribution
        else None,
        "receipts_rub": money_rub(totals["total_cohort_receipts"])
        if has_attribution
        else None,
    }


def _marketing_funnel(totals: dict[str, Any]) -> list[dict[str, Any]]:
    has_attribution = totals["has_attribution"]
    clicks_available = totals["clicks_available"]
    return [
        {
            "id": "tracked",
            "label": "Рекламные переходы",
            "value": len(totals["click_ids"]) if clicks_available else None,
        },
        {
            "id": "matched",
            "label": "Сопоставленные запуски",
            "value": len(totals["matched_click_ids"])
            if clicks_available
            else None,
        },
        {
            "id": "unique_starts",
            "label": "Уникальные люди, запустившие бота",
            "value": len(totals["start_keys"]) if clicks_available else None,
        },
        {
            "id": "submitted_people",
            "label": "Люди, отправившие заявку",
            "value": len(totals["submit_keys"]) if has_attribution else None,
        },
        {
            "id": "paid_people",
            "label": "Люди, оплатившие хотя бы один заказ",
            "value": len(totals["cohort_payer_keys"])
            if has_attribution
            else None,
        },
        {
            "id": "paid_orders",
            "label": "Оплаченные заказы когорты",
            "value": len(totals["cohort_order_keys"])
            if has_attribution
            else None,
        },
        {
            "id": "actual_paid_orders",
            "label": "Оплаченные заказы за период",
            "value": len(totals["actual_order_keys"])
            if has_attribution
            else None,
        },
    ]



def _marketing_metrics(totals: dict[str, Any]) -> list[dict[str, Any]]:
    has_attribution = totals["has_attribution"]
    spend_available = totals["spend_available"]
    total_spend = totals["total_spend"]
    return [
        metric(
            "ad_spend",
            "Фактический расход",
            money_rub(total_spend) if spend_available else None,
            unit="rub",
            quality="complete" if spend_available else "partial",
            quality_reason=None if spend_available else "no_spend_rows",
        ),
        metric(
            "attributed_receipts",
            "Фактические поступления по метке",
            money_rub(totals["total_receipts"]) if has_attribution else None,
            unit="rub",
        ),
        metric(
            "cohort_receipts",
            "Поступления когорты в окне наблюдения",
            money_rub(totals["total_cohort_receipts"])
            if has_attribution
            else None,
            unit="rub",
        ),
        metric(
            "unique_payers",
            "Уникальные платящие люди за период",
            len(totals["actual_payer_keys"]) if has_attribution else None,
            sample_size=len(totals["actual_order_keys"])
            if has_attribution
            else None,
        ),
        metric(
            "new_payers",
            "Новые платящие люди",
            totals["global_new_payers"] if has_attribution else None,
        ),
        metric(
            "cac",
            "CAC нового платящего",
            round(total_spend / totals["global_new_payers"] / 100, 2)
            if spend_available and totals["global_new_payers"]
            else None,
            unit="rub",
            quality="complete"
            if spend_available and totals["global_new_payers"]
            else "partial",
        ),
        metric(
            "gross_roas",
            "Gross ROAS (факт периода)",
            percent(totals["total_receipts"], total_spend) if total_spend else None,
            unit="percent",
            numerator=totals["total_receipts"],
            denominator=total_spend,
        ),
        metric(
            "cohort_conversion",
            "Конверсия запуска в оплату (когорта)",
            percent(
                len(totals["matched_cohort_payers"]), len(totals["start_keys"])
            )
            if totals["start_keys"]
            else None,
            unit="percent",
            numerator=len(totals["matched_cohort_payers"]),
            denominator=len(totals["start_keys"]),
            sample_size=len(totals["start_keys"]),
            quality="partial" if not totals["start_keys"] else "complete",
        ),
    ]


def _marketing_quality(
    inputs: dict[str, Any], totals: dict[str, Any]
) -> dict[str, Any]:
    return {
        "complete": bool(inputs["stats"] or inputs["clicks"]),
        "note": (
            "Переходы, люди и заказы считаются раздельно. Фактические поступления — "
            "только с оплатой внутри периода; когортные результаты — в окне наблюдения "
            "от первого привлечения. Сотрудники и тестовые события исключены."
        ),
        "data_from": min(
            (
                str(value)
                for value in (
                    [
                        row.get("occurred_at")
                        for row in (
                            inputs["clicks"] + inputs["stats"] + inputs["events"]
                        )
                    ]
                    + [app.created_at for app in inputs["apps"]]
                )
                if value
            ),
            default=None,
        ),
        "observation_days": inputs["observation_days"],
        "actual_period": True,
        "cohort_window_applied": True,
    }


def _marketing_response(
    inputs: dict[str, Any],
    *,
    rows: list[dict[str, Any]],
    totals: dict[str, Any],
    start,
    end,
    tz,
) -> dict[str, Any]:
    return {
        "period": {
            "from": start.isoformat(),
            "to_exclusive": end.isoformat(),
            "timezone": tz,
        },
        "rows": rows,
        "campaigns": inputs["campaigns"],
        "funnel_basis": "cohort",
        "actual": _marketing_actual_summary(totals),
        "cohort": _marketing_cohort_summary(inputs, totals),
        "funnel": _marketing_funnel(totals),
        "metrics": _marketing_metrics(totals),
        "quality": _marketing_quality(inputs, totals),
    }



def marketing_analytics(st, *, date_from=None, date_to=None, timezone_name=None,
                        campaign_id: str | None = None) -> dict:
    start, end, tz = owner_period(date_from, date_to, timezone_name)
    inputs = _marketing_inputs(st, start, end, campaign_id)
    rows, payloads = _marketing_rows(st, inputs, start=start, end=end)
    totals = _marketing_totals(
        st, inputs, rows=rows, payloads=payloads, start=start, end=end
    )
    return _marketing_response(
        inputs, rows=rows, totals=totals, start=start, end=end, tz=tz
    )


FORM_STEP_ORDER = (
    "work_type", "topic", "discipline", "customer_deadline", "deadline_time",
    "description", "complexity", "positions", "page_count", "journal",
    "parts_count", "part_titles", "attachments",
)
FORM_STEP_LABELS = {
    "work_type": "Выбрали категорию",
    "topic": "Указали тему",
    "discipline": "Указали дисциплину",
    "customer_deadline": "Выбрали дату сдачи",
    "deadline_time": "Выбрали время сдачи",
    "description": "Добавили пожелания",
    "complexity": "Указали сложность",
    "positions": "Указали позиции",
    "page_count": "Указали объём",
    "journal": "Указали журнал",
    "parts_count": "Выбрали число частей",
    "part_titles": "Указали названия частей",
    "attachments": "Загрузили материалы",
}
FORM_BASE_REQUIRED = (
    "work_type", "topic", "discipline", "customer_deadline", "deadline_time", "attachments",
)
FORM_OPTIONAL_STEPS = {"description", "journal"}
FORM_EVENT_NAMES = {
    "application_started", "application_resumed", "category_selected",
    "form_step_viewed", "form_step_completed", "form_step_back",
    "file_upload_started", "file_upload_completed", "file_upload_failed",
    "application_cancelled", "screen_opened",
}


def _required_steps_for(category: str | None) -> set[str]:
    steps = set(FORM_BASE_REQUIRED)
    if category in {"lab", "practice"}:
        steps |= {"complexity", "positions"}
    elif category == "formatting":
        steps.add("page_count")
    elif category in {"thesis_higher", "thesis_spo"}:
        steps |= {"parts_count", "part_titles"}
    return steps


def _step_applies(category: str | None, step: str) -> bool:
    if step in _required_steps_for(category):
        return True
    if step == "description":
        return True
    return step == "journal" and category == "article_rinc"


def _infer_platform(row: dict[str, Any]) -> str:
    explicit = (row.get("properties") or {}).get("platform")
    if explicit:
        return str(explicit)
    version = str(row.get("ui_version") or "")
    if version.startswith("customer_payment"):
        return "telegram_miniapp"
    if version.startswith("bot_"):
        return "telegram_bot"
    return "unknown"


def _events(st, start, end) -> list[dict[str, Any]]:
    internal_visitors = internal_visitor_keys(st)
    return [
        row for row in events_for_period(st, start, end)
        if not _is_test_row(row)
        and str(row.get("visitor_id") or "") not in internal_visitors
    ]


def _form_attempts(
    telemetry: list[dict[str, Any]], submissions: list[dict[str, Any]]
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], int]:
    attempts: dict[str, dict[str, Any]] = {}
    invalid_client_submissions = 0

    def attempt_row(attempt_id: str, row: dict[str, Any]) -> dict[str, Any]:
        return attempts.setdefault(
            attempt_id,
            {
                "attempt_id": attempt_id,
                "visitor_id": row.get("visitor_id"),
                "version": row.get("ui_version"),
                "started": False,
                "started_at": None,
                "category": None,
                "completed": set(),
                "completed_at": {},
                "viewed_at": {},
                "completions": defaultdict(int),
                "backs": 0,
                "submitted": False,
                "cancelled": False,
                "first_at": None,
            },
        )

    def touch(item: dict[str, Any], row: dict[str, Any]) -> Any:
        occurred = parse_dt(row.get("occurred_at"))
        if occurred and (item["first_at"] is None or occurred < item["first_at"]):
            item["first_at"] = occurred
        if not item["visitor_id"] and row.get("visitor_id"):
            item["visitor_id"] = row.get("visitor_id")
        if not item["version"] and row.get("ui_version"):
            item["version"] = row.get("ui_version")
        return occurred

    for row in telemetry:
        attempt = row.get("attempt_id")
        name = str(row.get("event_name") or "")
        if not attempt or name not in FORM_EVENT_NAMES:
            continue
        item = attempt_row(str(attempt), row)
        occurred = touch(item, row)
        props = row.get("properties") or {}
        if name in {"application_started", "application_resumed"}:
            item["started"] = True
            item["started_at"] = item["started_at"] or occurred
        elif name == "category_selected":
            item["category"] = str(props.get("category_id") or "") or None
            item["completed"].add("work_type")
            item["completed_at"].setdefault("work_type", occurred)
        elif name == "form_step_completed":
            step = str(props.get("step_id") or row.get("screen_id") or "unknown")
            item["completed"].add(step)
            item["completions"][step] += 1
            item["completed_at"].setdefault(step, occurred)
        elif name == "form_step_viewed":
            step = str(props.get("step_id") or row.get("screen_id") or "unknown")
            item["viewed_at"].setdefault(step, occurred)
        elif name == "form_step_back":
            item["backs"] += 1
        elif name == "application_cancelled":
            item["cancelled"] = True
        elif name == "application_submitted":
            # Domain facts are accepted only from CRM; ignore forged client rows.
            invalid_client_submissions += 1
    # application_submitted is an authoritative CRM domain event. Its request_key
    # is the draft/application id, which is also the attempt id used by the bot.
    for row in submissions:
        attempt = str(row.get("request_key") or row.get("attempt_id") or "")
        if not attempt:
            continue
        item = attempt_row(attempt, row)
        occurred = touch(item, row)
        item["submitted"] = True
        item["started"] = True
        item["started_at"] = item["started_at"] or occurred
    return attempts, [row for row in attempts.values() if row["started"]], invalid_client_submissions


def _form_funnel(started_attempts: list[dict[str, Any]]) -> dict[str, Any]:
    form_steps = []
    for step in FORM_STEP_ORDER:
        value = sum(1 for row in started_attempts if step in row["completed"])
        applicable = sum(
            1 for row in started_attempts if _step_applies(row["category"], step)
        )
        form_steps.append(
            {
                "id": step,
                "step_id": step,
                "label": FORM_STEP_LABELS[step],
                "value": value,
                "applicable": applicable,
                "completion_rate": percent(value, applicable) if applicable else None,
                "required": step not in FORM_OPTIONAL_STEPS,
                "optional": step in FORM_OPTIONAL_STEPS,
                "conditional": step not in FORM_BASE_REQUIRED
                and step not in FORM_OPTIONAL_STEPS,
            }
        )
    required_done = sum(
        1
        for row in started_attempts
        if _required_steps_for(row["category"]).issubset(row["completed"])
    )
    submitted_count = sum(1 for row in started_attempts if row["submitted"])
    cancelled_count = sum(1 for row in started_attempts if row["cancelled"])
    retries = sum(
        max(0, count - 1)
        for row in started_attempts
        for count in row["completions"].values()
    )
    back_navigation = sum(row["backs"] for row in started_attempts)
    retry_attempts = sum(
        1
        for row in started_attempts
        if row["backs"] or any(count > 1 for count in row["completions"].values())
    )
    funnel = [
        {
            "id": "started",
            "label": "Начали оформление",
            "value": len(started_attempts),
        },
        *form_steps,
        {
            "id": "step",
            "label": "Прошли все обязательные шаги",
            "value": required_done,
        },
        {
            "id": "submitted",
            "label": "Заявка создана на сервере",
            "value": submitted_count,
        },
        {"id": "cancelled", "label": "Явно отменили", "value": cancelled_count},
    ]
    return {
        "form_steps": form_steps,
        "required_done": required_done,
        "submitted_count": submitted_count,
        "cancelled_count": cancelled_count,
        "retries": retries,
        "back_navigation": back_navigation,
        "retry_attempts": retry_attempts,
        "funnel": funnel,
    }



def _button_stats(telemetry: list[dict[str, Any]]) -> list[dict[str, Any]]:
    button_rows: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "action_id": "",
            "started": 0,
            "success": 0,
            "failed": 0,
            "retry": 0,
            "visitors": set(),
        }
    )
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
        buttons.append(
            {
                "action_id": item["action_id"],
                "started": item["started"],
                "success": item["success"],
                "failed": item["failed"],
                "unique_visitors": len(item["visitors"]),
                "failure_rate": percent(item["failed"], terminal),
                "success_rate": percent(item["success"], item["started"])
                if item["started"]
                else None,
            }
        )
    return buttons


def _error_stats(telemetry: list[dict[str, Any]]) -> list[dict[str, Any]]:
    error_rows: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"code": "", "count": 0, "visitors": set()}
    )
    for row in telemetry:
        if row.get("event_name") not in {
            "action_failed",
            "form_validation_error",
            "file_upload_failed",
            "frontend_error",
        }:
            continue
        code = str(
            (row.get("properties") or {}).get("error_code") or row.get("event_name")
        )
        item = error_rows[code]
        item["code"] = code
        item["count"] += 1
        item["visitors"].add(row.get("visitor_id"))
    return [
        {
            "code": row["code"],
            "count": row["count"],
            "visitors": len(row["visitors"]),
        }
        for row in sorted(
            error_rows.values(), key=lambda item: item["count"], reverse=True
        )
    ]


def _platform_stats(telemetry: list[dict[str, Any]]) -> list[dict[str, Any]]:
    platform_rows: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"events": 0, "visitors": set(), "sessions": set()}
    )
    for row in telemetry:
        platform = _infer_platform(row)
        item = platform_rows[platform]
        item["events"] += 1
        if row.get("visitor_id"):
            item["visitors"].add(row.get("visitor_id"))
        if row.get("session_id"):
            item["sessions"].add(row.get("session_id"))
    return [
        {
            "platform": key,
            "events": item["events"],
            "visitors": len(item["visitors"]),
            "sessions": len(item["sessions"]),
        }
        for key, item in sorted(platform_rows.items())
    ]


def _version_stats(
    telemetry: list[dict[str, Any]], started_attempts: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    version_rows: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"events": 0, "errors": 0, "submitted": 0, "visitors": set()}
    )
    for row in telemetry:
        version = row.get("ui_version") or "unknown"
        item = version_rows[version]
        item["events"] += 1
        if row.get("visitor_id"):
            item["visitors"].add(row.get("visitor_id"))
        if row.get("event_name") in {
            "action_failed",
            "frontend_error",
            "file_upload_failed",
            "form_validation_error",
        }:
            item["errors"] += 1
    # Submission is a CRM domain fact. The UI version is joined by attempt_id,
    # because client telemetry must never forge application_submitted.
    for row in started_attempts:
        if not row["submitted"]:
            continue
        version_rows[row["version"] or "unknown"]["submitted"] += 1
    return [
        {
            "version": key,
            "events": item["events"],
            "errors": item["errors"],
            "submitted": item["submitted"],
            "visitors": len(item["visitors"]),
        }
        for key, item in sorted(version_rows.items())
    ]



def _feedback_stats(telemetry: list[dict[str, Any]]) -> dict[str, Any]:
    feedback = [
        row for row in telemetry if row.get("event_name") == "feedback_submitted"
    ]
    ratings = []
    for row in feedback:
        try:
            rating = float((row.get("properties") or {}).get("rating"))
        except (TypeError, ValueError):
            continue
        if 1 <= rating <= 5:
            ratings.append(rating)
    prompted = sum(
        1 for row in telemetry if row.get("event_name") == "feedback_prompted"
    )
    return {
        "prompted": prompted,
        "answered": len(feedback),
        "positive": sum(1 for value in ratings if value >= 4),
        "csat": percent(sum(1 for value in ratings if value >= 4), len(ratings)),
        "available": bool(prompted),
    }


def _timing_stats(
    telemetry: list[dict[str, Any]], started_attempts: list[dict[str, Any]]
) -> dict[str, Any]:
    durations = []
    for row in telemetry:
        if row.get("event_name") != "performance_measured":
            continue
        value = (row.get("properties") or {}).get("duration_ms")
        try:
            durations.append(float(value))
        except (TypeError, ValueError):
            continue
    step_durations: dict[str, list[float]] = defaultdict(list)
    for item in started_attempts:
        for step, completed_at in item["completed_at"].items():
            viewed_at = (
                item["viewed_at"].get(step)
                or item["started_at"]
                or item["first_at"]
            )
            if not viewed_at or not completed_at or completed_at < viewed_at:
                continue
            step_durations[step].append(
                (completed_at - viewed_at).total_seconds() * 1000.0
            )
    step_time = [
        {
            "step_id": step,
            "label": FORM_STEP_LABELS.get(step, step),
            "samples": len(step_durations[step]),
            "p50_ms": _percentile(step_durations[step], 0.5),
            "p90_ms": _percentile(step_durations[step], 0.9),
        }
        for step in FORM_STEP_ORDER
        if step_durations.get(step)
    ]
    return {
        "samples": len(durations),
        "p50_ms": _percentile(durations, 0.5),
        "p90_ms": _percentile(durations, 0.9),
        "form_samples": sum(len(values) for values in step_durations.values()),
        "form_steps": step_time,
    }



def product_analytics(st, *, date_from=None, date_to=None, timezone_name=None) -> dict:
    start, end, tz = owner_period(date_from, date_to, timezone_name)
    events = _events(st, start, end)
    telemetry = [row for row in events if row.get("origin") == "miniapp"]
    internal = internal_telegram_ids(st)
    app_by_id = dict(st.applications)
    submissions = []
    for row in events:
        if row.get("origin") != "domain" or row.get("event_name") != "application_submitted":
            continue
        app = app_by_id.get(str(row.get("request_key") or row.get("attempt_id") or ""))
        if app and app.customer_telegram_id in internal:
            continue
        submissions.append(row)

    _attempts, started_attempts, invalid_client_submissions = _form_attempts(
        telemetry, submissions
    )
    form = _form_funnel(started_attempts)
    timing = _timing_stats(telemetry, started_attempts)
    from bot import crm_db

    return {
        "period": {
            "from": start.isoformat(),
            "to_exclusive": end.isoformat(),
            "timezone": tz,
        },
        "tabs": [
            "funnel",
            "buttons",
            "paths",
            "errors",
            "time",
            "devices",
            "feedback",
            "versions",
        ],
        "funnel": form["funnel"],
        "form_steps": form["form_steps"],
        "buttons": _button_stats(telemetry),
        "errors": _error_stats(telemetry),
        "devices": _platform_stats(telemetry),
        "versions": _version_stats(telemetry, started_attempts),
        "feedback": _feedback_stats(telemetry),
        "time": timing,
        "attempts": {
            "started": len(started_attempts),
            "required_steps_completed": form["required_done"],
            "submitted": form["submitted_count"],
            "cancelled": form["cancelled_count"],
            "retries": form["retries"],
            "back_navigation": form["back_navigation"],
            "retry_attempts": form["retry_attempts"],
        },
        "paths": _paths(telemetry),
        "quality": {
            "complete": bool(telemetry or submissions),
            "event_count": len(telemetry),
            "submitted_count": form["submitted_count"],
            "domain_submission_rows": len(submissions),
            "invalid_client_submissions": invalid_client_submissions,
            "data_from": min(
                (row.get("occurred_at") for row in telemetry), default=None
            ),
            "event_storage": (
                "postgresql_append_only"
                if crm_db.crm_pg_enabled()
                else "json_fallback"
            ),
            "retention_days": int(
                settings_document(st).get("telemetry_retention_days") or 180
            ),
            "note": (
                "Нет событий — нет данных, а не нулевая конверсия. Отправка заявки "
                "учитывается только из доменного события CRM."
            ),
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
        if order.status not in TERMINAL_STATUSES
    ]
    free_apps = [
        app for app in st.applications.values()
        if app.status == ApplicationStatus.AWAITING_PRICE and not _manager_of(app)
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
