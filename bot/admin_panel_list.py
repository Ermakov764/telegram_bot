"""Admin-wide CRM lists (all applications, not scoped to one manager)."""

from __future__ import annotations

from datetime import datetime, timezone

from bot import manager_panel as panel
from bot.storage import MemoryStore


BOARD_STATUS_ORDER = [
    "verify",
    "review",
    "refund",
    "payout",
    "quote",
    "wait",
    "assign",
    "found",
    "agree",
    "work",
    "revision",
    "ready",
    "delivered",
    "closed",
    "new",
]

STATUS_LABELS = {
    "new": "Новая заявка",
    "quote": "Формирование заказа",
    "wait": "Ожидает перевода",
    "verify": "Проверить оплату",
    "assign": "Поиск исполнителя",
    "found": "Кандидаты найдены",
    "agree": "Согласование",
    "work": "В работе",
    "review": "Проверка результата",
    "revision": "Доработка",
    "ready": "Готово",
    "delivered": "Выдано",
    "payout": "Выплата",
    "refund": "Возврат",
    "closed": "Закрыто",
}


def _is_free(app, assigned: int | None) -> bool:
    return assigned is None and app.status == "awaiting_price"


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except (TypeError, ValueError):
        return None


def _is_late(app, status: str) -> bool:
    if status == "closed":
        return False
    deadline = _parse_dt(app.customer_deadline_at)
    if not deadline:
        return False
    return deadline < datetime.now(timezone.utc)


def _is_orphan(st: MemoryStore, app, assigned: int | None) -> bool:
    if app.manager_panel.get("admin_orphan"):
        return True
    if assigned is None:
        return False
    from bot.config import settings

    ids = set(settings.manager_ids())
    for uid, role in st.roles.items():
        if role == "manager":
            ids.add(uid)
    return assigned not in ids


def _reconcile_ids(st: MemoryStore) -> set[str]:
    from bot.manager_workspace_api import workspace

    out: set[str] = set()
    for key in st.manager_workspace:
        try:
            mid = int(key)
        except (TypeError, ValueError):
            continue
        prefs = workspace(mid).get("preferences") or {}
        for row_id in prefs.get("reconcile") or []:
            out.add(str(row_id))
    return out


def row_signals(st: MemoryStore, app, row: dict, reconcile: set[str]) -> list[dict]:
    sigs: list[dict] = []
    if row.get("free"):
        sigs.append({"code": "free", "label": "Свободная заявка"})
    if row.get("orphan"):
        sigs.append({"code": "orphan", "label": "Нужен новый ответственный"})
    if row.get("late"):
        sigs.append({"code": "late", "label": "Просрочено по сроку заказчика"})
    if row.get("status") == "assign":
        sigs.append({"code": "exec", "label": "Поиск исполнителя"})
    if row["id"] in reconcile:
        sigs.append({"code": "fin", "label": "Необходима финансовая сверка"})
    return sigs


def admin_summary_row(st: MemoryStore, app) -> dict:
    order = st.order_for_application(app.id)
    assigned = panel.owner(st, app)
    status = panel.row_status(st, app, order)
    meta = app.manager_panel
    amount = app.price_rub or (order.price_rub if order else 0) or 0
    return {
        "id": app.id,
        "displayId": meta.get("number", app.id[:8]),
        "title": app.topic or app.work_type_name,
        "workType": app.work_type_name,
        "kind": "order" if order else "app",
        "status": status,
        "statusLabel": STATUS_LABELS.get(status, status),
        "managerId": str(assigned) if assigned else None,
        "free": _is_free(app, assigned),
        "owner": assigned is not None,
        "amount": amount,
        "person": meta.get("customer_name") or f"Заказчик {app.customer_telegram_id}",
        "due": panel.local_time(app.customer_deadline_at).replace("T", " "),
        "executor": f"Исполнитель {order.executor_telegram_id}" if order and order.executor_telegram_id else None,
        "closed": status == "closed",
        "late": _is_late(app, status),
        "orphan": _is_orphan(st, app, assigned),
    }


def enrich_admin_row(st: MemoryStore, row: dict, reconcile: set[str] | None = None) -> dict:
    recon = reconcile if reconcile is not None else _reconcile_ids(st)
    row = dict(row)
    row["reconcile"] = row["id"] in recon
    row["signals"] = row_signals(st, st.applications[row["id"]], row, recon)
    return row


def list_admin_rows(
    st: MemoryStore,
    *,
    kind: str = "all",
    free_only: bool = False,
    assigned_only: bool = False,
    manager_id: str = "all",
    status: str = "all",
    search: str = "",
    include_closed: bool = False,
    offset: int = 0,
    limit: int = 50,
) -> dict:
    limit = max(1, min(limit, 500))
    offset = max(0, offset)
    q = (search or "").strip().lower()
    reconcile = _reconcile_ids(st)
    rows: list[dict] = []
    for app in sorted(st.applications.values(), key=lambda value: value.created_at, reverse=True):
        row = enrich_admin_row(st, admin_summary_row(st, app), reconcile)
        if not include_closed and row["closed"]:
            continue
        if kind == "app" and row["kind"] != "app":
            continue
        if kind == "order" and row["kind"] != "order":
            continue
        if free_only and not row["free"]:
            continue
        if assigned_only and row["free"]:
            continue
        if manager_id not in ("all", "", "orphan") and row["managerId"] != manager_id:
            continue
        if manager_id == "orphan" and row["managerId"]:
            continue
        if status == "late" and not row.get("late"):
            continue
        if status not in ("all", "", "late") and row["status"] != status:
            continue
        if q:
            hay = " ".join(
                [
                    row["id"],
                    row["displayId"],
                    row["title"],
                    row["workType"] or "",
                    row["person"],
                    row["managerId"] or "",
                ]
            ).lower()
            if q not in hay:
                continue
        rows.append(row)
    total = len(rows)
    page = rows[offset : offset + limit]
    free_count = sum(1 for app in st.applications.values() if _is_free(app, panel.owner(st, app)))
    active_orders = sum(
        1
        for app in st.applications.values()
        if (o := st.order_for_application(app.id)) is not None and panel.row_status(st, app, o) != "closed"
    )
    late_count = 0
    orphan_count = 0
    for app in st.applications.values():
        order = st.order_for_application(app.id)
        st_label = panel.row_status(st, app, order)
        if st_label == "closed":
            continue
        summary = admin_summary_row(st, app)
        if summary.get("late"):
            late_count += 1
        if summary.get("orphan"):
            orphan_count += 1
    return {
        "rows": page,
        "total": total,
        "offset": offset,
        "limit": limit,
        "reconcileIds": sorted(reconcile),
        "counts": {
            "free": free_count,
            "activeOrders": active_orders,
            "late": late_count,
            "orphan": orphan_count,
            "reconcile": len(reconcile),
        },
    }


FINANCE_TYPE_LABELS = {
    "in": "Поступление",
    "out": "Выплата",
    "refund": "Возврат",
    "check": "Сверка",
}


def finance_operations(st: MemoryStore, *, manager_id: str = "all", kind: str = "all") -> list[dict]:
    reconcile = _reconcile_ids(st)
    out: list[dict] = []
    for app in st.applications.values():
        row = enrich_admin_row(st, admin_summary_row(st, app), reconcile)
        if manager_id not in ("all", "", "orphan") and row.get("managerId") != manager_id:
            continue
        if manager_id == "orphan" and not row.get("orphan"):
            continue
        order = st.order_for_application(app.id)
        status = row["status"]
        stages = app.payment_stages or []
        if stages:
            for index, stage in enumerate(stages):
                price = stage.get("amount_rub") or stage.get("price_rub") or 0
                fee = (stage.get("executor_fee_kopecks") or 0) // 100
                if stage.get("paid_at"):
                    out.append(
                        {
                            "id": f"{app.id}|in|{index}",
                            "appId": app.id,
                            "kind": "in",
                            "kindLabel": FINANCE_TYPE_LABELS["in"],
                            "stageIndex": index,
                            "amount": price,
                            "state": "Подтверждена",
                            "row": row,
                        }
                    )
                elif index == (app.current_stage or 0) and status in ("verify", "wait"):
                    out.append(
                        {
                            "id": f"{app.id}|in|{index}",
                            "appId": app.id,
                            "kind": "in",
                            "kindLabel": FINANCE_TYPE_LABELS["in"],
                            "stageIndex": index,
                            "amount": price,
                            "state": "Чек на проверке" if status == "verify" else "Ожидается",
                            "row": row,
                        }
                    )
                if stage.get("paid_out_at"):
                    out.append(
                        {
                            "id": f"{app.id}|out|{index}",
                            "appId": app.id,
                            "kind": "out",
                            "kindLabel": FINANCE_TYPE_LABELS["out"],
                            "stageIndex": index,
                            "amount": fee,
                            "state": "Подтверждена",
                            "row": row,
                        }
                    )
                elif stage.get("paid_at") and status in ("payout", "refund"):
                    out.append(
                        {
                            "id": f"{app.id}|out|{index}",
                            "appId": app.id,
                            "kind": "out",
                            "kindLabel": FINANCE_TYPE_LABELS["out"],
                            "stageIndex": index,
                            "amount": fee,
                            "state": "Ожидается выплата",
                            "row": row,
                        }
                    )
        else:
            if status in ("verify", "wait"):
                out.append(
                    {
                        "id": f"{app.id}|in|",
                        "appId": app.id,
                        "kind": "in",
                        "kindLabel": FINANCE_TYPE_LABELS["in"],
                        "stageIndex": None,
                        "amount": row.get("amount") or 0,
                        "state": "Чек на проверке" if status == "verify" else "Ожидается",
                        "row": row,
                    }
                )
            if status == "payout" and order:
                out.append(
                    {
                        "id": f"{app.id}|out|",
                        "appId": app.id,
                        "kind": "out",
                        "kindLabel": FINANCE_TYPE_LABELS["out"],
                        "stageIndex": None,
                        "amount": (order.executor_payout_kopecks or 0) // 100,
                        "state": "Ожидается выплата",
                        "row": row,
                    }
                )
            if status == "refund":
                out.append(
                    {
                        "id": f"{app.id}|refund|",
                        "appId": app.id,
                        "kind": "refund",
                        "kindLabel": FINANCE_TYPE_LABELS["refund"],
                        "stageIndex": None,
                        "amount": row.get("amount") or 0,
                        "state": "Ожидается возврат",
                        "row": row,
                    }
                )
        if app.id in reconcile:
            out.append(
                {
                    "id": f"{app.id}|check|",
                    "appId": app.id,
                    "kind": "check",
                    "kindLabel": FINANCE_TYPE_LABELS["check"],
                    "stageIndex": None,
                    "amount": None,
                    "state": "Требуется сверка",
                    "row": row,
                }
            )
    if kind not in ("all", ""):
        out = [item for item in out if item["kind"] == kind]
    return out


def board_lanes(rows: list[dict]) -> list[dict]:
    by_status: dict[str, list[dict]] = {}
    for row in rows:
        by_status.setdefault(row["status"], []).append(row)
    lanes = []
    seen = set()
    for status in BOARD_STATUS_ORDER:
        if status in by_status:
            lanes.append(
                {
                    "status": status,
                    "label": STATUS_LABELS.get(status, status),
                    "rows": by_status[status],
                }
            )
            seen.add(status)
    for status, items in sorted(by_status.items()):
        if status not in seen:
            lanes.append(
                {
                    "status": status,
                    "label": STATUS_LABELS.get(status, status),
                    "rows": items,
                }
            )
    return lanes