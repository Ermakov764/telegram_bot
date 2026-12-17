"""Employee history attributed to operation actors and accrual recipients."""
from collections import defaultdict

from bot.domain_statuses import TERMINAL_STATUSES
from bot.owner_model import in_period, manager_rows, metric, money_rub, period


def _actor(value):
    try:
        return int(value) or None
    except (ValueError, TypeError):
        return None


def historical_facts(st):
    from bot.owner_analytics import _receipt_rows

    facts = []
    accepted = set()
    for row in sorted(st.audit_log, key=lambda row: row.get("created_at", "")):
        action = row.get("action")
        if action == "application.accepted" and row.get("entity_id") not in accepted:
            accepted.add(row["entity_id"])
            facts.append(("applications", row.get("actor_id"), row.get("created_at"), row["entity_id"], 0))
        elif action == "application.quote_created":
            facts.append(("quotes", row.get("actor_id"), row.get("created_at"), row["entity_id"], 0))
    # Historical task events carry the original actor even after reassignment.
    for row in sorted(st.task_events, key=lambda row: row.get("created_at", "")):
        task = st.work_tasks.get(row.get("task_id"))
        if row.get("event") != "task.claimed" or not task or task.task_type != "quote" or task.entity_id in accepted:
            continue
        accepted.add(task.entity_id)
        facts.append(("applications", row.get("actor_id"), row.get("created_at"), task.entity_id, 0))
    for row in _receipt_rows(st):
        kind = "receipts" if row["type"] == "customer_receipt" else "refunds"
        facts.append((kind, row.get("actor_id"), row.get("actual_at"), row["app_id"], row["amount_kopecks"]))
    completed = set()
    for row in sorted(st.status_history, key=lambda row: row.get("created_at", "")):
        if row.get("entity_type") != "order" or row.get("new_status") != "closed" or row.get("entity_id") in completed:
            continue
        completed.add(row["entity_id"])
        facts.append(("completed", row.get("actor_id"), row.get("created_at"), row["entity_id"], 0))
    for row in st.owner_accruals:
        if row.get("state") == "reversed":
            continue
        facts.append(("accruals", row.get("manager_id"), row.get("created_at"), row["id"], int(row.get("amount_kopecks") or 0)))
    return facts, accepted, completed


def team_analytics(st, *, date_from=None, date_to=None, timezone_name=None):
    from bot.owner_analytics import _manager_of

    start, end, zone = period(date_from, date_to, timezone_name, data_store=st)
    facts, accepted, completed = historical_facts(st)
    known = {_actor(row["id"]) for row in manager_rows(st)}
    known.update(_manager_of(app) for app in st.applications.values())
    known.update(_actor(row[1]) for row in facts)
    from bot.staff_registry import staff_ids_for_role
    from bot.config import settings

    excluded = staff_ids_for_role("superuser") | settings.developer_ids()
    known -= excluded
    counters = defaultdict(lambda: defaultdict(int))
    paid_apps = defaultdict(set)
    unknown = defaultdict(int)
    for kind, actor, occurred, entity, amount in facts:
        if _actor(actor) in excluded or not in_period(occurred, start, end):
            continue
        manager = _actor(actor)
        if manager is None:
            unknown[kind] += 1
            continue
        counters[manager][kind] += amount if kind in {"receipts", "refunds", "accruals"} else 1
        if kind == "receipts":
            paid_apps[manager].add(entity)
    rows = []
    for manager in sorted(known - {None}):
        owned = [app for app in st.applications.values() if _manager_of(app) == manager]
        count = counters[manager]
        transfers = [row for app in st.applications.values() for row in app.manager_panel.get("transfers", [])
                     if in_period(row.get("time"), start, end)]
        rows.append({
            "id": manager, "name": f"Менеджер {manager}", "applications": count["applications"],
            "quotes": count["quotes"], "paid_orders": len(paid_apps[manager]), "completed": count["completed"],
            "receipts_rub": money_rub(count["receipts"]), "refunds_rub": money_rub(count["refunds"]),
            "accruals_rub": money_rub(count["accruals"]),
            "conversion": None,  # Operation actors alone do not define a consistent acquisition cohort.
            "active_now": sum(app.status not in TERMINAL_STATUSES for app in owned),
            "open_tasks": sum(task.claimed_by == manager and task.status in {"queued", "claimed"} for task in st.work_tasks.values()),
            "transfers_in": sum(_actor(row.get("to")) == manager for row in transfers),
            "transfers_out": sum(_actor(row.get("from")) == manager for row in transfers),
            "issue_count": len((st.manager_workspace.get(str(manager)) or {}).get("issues") or []),
        })
    missing_claims = sum(app.status != "draft" and app.id not in accepted for app in st.applications.values())
    missing_completions = sum(order.status == "closed" and order.id not in completed for order in st.orders.values())
    return {
        "period": {"from": start.isoformat(), "to_exclusive": end.isoformat(), "timezone": zone},
        "rows": rows,
        "metrics": [metric("team_size", "Менеджеров с работой", len(rows)),
                    metric("team_paid_orders", "Оплаченных заказов команды", len(set().union(*paid_apps.values()))),
                    metric("team_receipts", "Поступления команды", round(sum(row["receipts_rub"] for row in rows), 2), unit="rub")],
        "quality": {"complete": not unknown and not missing_claims and not missing_completions,
                    "unattributed_operations": dict(unknown), "applications_without_claim_history": missing_claims,
                    "orders_without_completion_history": missing_completions,
                    "completion_attribution": "actor_of_first_order_closed_transition",
                    "note": "История учитывает автора операции и получателя начисления. Текущая нагрузка учитывает ответственного. Конверсия требует отдельной когорты."},
    }
