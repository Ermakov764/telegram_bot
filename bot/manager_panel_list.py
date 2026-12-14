"""Server-side filtering, sorting and pagination for manager panel lists (UX-03)."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from bot import manager_panel as panel
from bot.storage import MemoryStore

STATUS_ORDER = [
    "verify",
    "review",
    "refund",
    "payout",
    "quote",
    "new",
    "wait",
    "assign",
    "found",
    "agree",
    "work",
    "revision",
    "ready",
    "delivered",
    "closed",
]


def _is_continuation(row: dict) -> bool:
    return bool(
        row.get("kind") == "order"
        and row.get("paymentStages")
        and (row.get("stageIndex") or 0) > 0
        and row.get("status") in ("wait", "verify")
    )


def _in_apps(row: dict) -> bool:
    return row.get("kind") == "app" or _is_continuation(row)


def _pending_payouts(row: dict) -> list:
    stages = row.get("paymentStages") or []
    return [
        i
        for i, st in enumerate(stages)
        if st.get("accepted") and st.get("paid") and st.get("issued") and not st.get("paidOut")
    ]


def _row_hot(row: dict) -> bool:
    if row.get("customerFeedbackPending"):
        return True
    if row.get("status") in {
        "verify",
        "review",
        "refund",
        "agree",
        "new",
        "quote",
        "payout",
        "ready",
    }:
        return True
    if _pending_payouts(row):
        return True
    for st in row.get("paymentStages") or []:
        if st.get("revisionState") in ("pending", "search"):
            return True
    return False


def _scope_row(row: dict) -> bool:
    return bool(
        row.get("owner")
        or (not row.get("owner") and row.get("kind") == "app" and row.get("status") == "new")
    )


def _panel_filter(row: dict, panel: str, ui_filter: str, *, board: bool) -> bool:
    status = row.get("status")
    if panel == "tasks":
        return board or _row_hot(row) or bool(row.get("unread"))
    if panel == "apps":
        return _in_apps(row)
    if panel == "orders":
        return row.get("kind") == "order" and not _is_continuation(row)
    if panel == "chats":
        return bool(row.get("owner")) and status != "closed"
    if panel == "finance":
        return status in {"verify", "payout", "refund"} or bool(_pending_payouts(row))
    return True


def _apply_ui_filter(row: dict, panel: str, ui_filter: str, *, board: bool) -> bool:
    status = row.get("status")
    if ui_filter == "continuation":
        return _is_continuation(row)
    if ui_filter == "mine":
        if panel == "apps":
            return bool(row.get("owner"))
        return bool(row.get("owner")) and status != "closed"
    if ui_filter == "others":
        return bool(row.get("owner")) is False and row.get("managerId")
    if panel == "tasks" and not board and ui_filter not in {"all", "mine"}:
        if not row.get("owner") and ui_filter not in {"new", "others"}:
            pass
    if ui_filter == "new":
        return not row.get("owner")
    if ui_filter == "archive":
        return status == "closed"
    if ui_filter == "active":
        return status != "closed"
    if ui_filter == "unread":
        return bool(row.get("unread"))
    if ui_filter in {"verify", "review", "payout", "refund"}:
        return status == ui_filter or (
            ui_filter == "payout" and bool(_pending_payouts(row))
        )
    return True


def _sort_key(row: dict, sort: str) -> tuple:
    status = row.get("status")
    rank = STATUS_ORDER.index(status) if status in STATUS_ORDER else 99
    if sort == "unread":
        return (-(row.get("unread") or 0), rank)
    if sort == "deadline":
        due = row.get("customerDeadline") or ""
        return (due or "9999", rank)
    if sort == "amount":
        return (-(row.get("amount") or 0), rank)
    hot = 1 if (_row_hot(row) or row.get("unread")) else 0
    return (-hot, rank, -(row.get("unread") or 0))


def list_requests(
    st: MemoryStore,
    manager_id: int,
    *,
    panel_name: str = "apps",
    ui_filter: str = "all",
    search: str = "",
    status: str = "all",
    statuses: str = "",
    sort: str = "priority",
    offset: int = 0,
    limit: int = 12,
    board: bool = True,
    quick: str = "",
    pinned: str = "",
) -> dict:
    limit = max(1, min(limit, 50))
    offset = max(0, offset)
    if panel_name == "orders" and ui_filter == "all":
        ui_filter = "active"
    quick_filters = set(quick.split(",")) - {""}
    pinned_ids = set(pinned.split(",")) - {""}
    status_filter = {item.strip() for item in (statuses or "").split(",") if item.strip()}
    rows_out: list[dict] = []
    status_counts: dict[str, int] = {}
    search_l = (search or "").strip().lower()

    for app in sorted(st.applications.values(), key=lambda value: value.created_at, reverse=True):
        assigned = panel_mod_owner(st, app)
        if assigned != manager_id and not (assigned is None and app.status == "awaiting_price"):
            continue
        row, files, messages, notes = panel.row_projection(st, app, manager_id)
        row["unread"] = _row_unread(st, app, manager_id, assigned)
        if not _scope_row(row):
            continue
        if not _panel_filter(row, panel_name, ui_filter, board=board):
            continue
        if not _apply_ui_filter(row, panel_name, ui_filter, board=board):
            continue
        if panel_name == "tasks" and not board:
            if ui_filter not in {"mine", "others", "new"} and not row.get("owner"):
                continue
            if not row.get("owner") and not _row_hot(row) and not row.get("unread"):
                continue
        if not workspace_matches(row, quick_filters, pinned_ids):
            continue
        st_key = row.get("status") or "unknown"
        status_counts[st_key] = status_counts.get(st_key, 0) + 1
        if status not in ("all", "") and st_key != status:
            continue
        if status_filter and st_key not in status_filter:
            continue
        if search_l:
            hay = " ".join(
                str(row.get(k) or "")
                for k in ("id", "displayId", "title", "person", "executor")
            ).lower()
            if search_l not in hay:
                continue
        rows_out.append(row)

    rows_out.sort(key=lambda r: (not (r["id"] in pinned_ids and r.get("owner")), _sort_key(r, sort)))
    total = len(rows_out)
    page_rows = rows_out[offset : offset + limit]
    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "panel": panel_name,
        "filter": ui_filter,
        "status": status,
        "sort": sort,
        "statusCounts": status_counts,
        "rows": page_rows,
    }


def panel_mod_owner(st: MemoryStore, app) -> int | None:
    return panel.owner(st, app)

def workspace_matches(row: dict, filters: set[str], pinned: set[str]) -> bool:
    if "pin" in filters and not (row.get("owner") and row["id"] in pinned):
        return False
    if "unread" in filters and not row.get("unread"):
        return False
    stages = row.get("paymentStages") or []
    stage_index = row.get("stageIndex") or 0
    stage = stages[stage_index] if 0 <= stage_index < len(stages) else {}
    executor_phase = row.get("status") in {"assign", "found", "agree", "work", "revision"}
    due = (stage.get("execDue") if executor_phase else stage.get("clientDue")) or (row.get("executorDeadline") if executor_phase else row.get("customerDeadline")) or row.get("customerDeadline")
    if filters & {"today", "overdue"}:
        if not due or row.get("status") == "closed":
            return False
        try:
            deadline = datetime.fromisoformat(due.replace("Z", "+00:00"))
            if deadline.tzinfo is None:
                deadline = deadline.replace(tzinfo=ZoneInfo("Europe/Moscow"))
        except (ValueError, TypeError):
            return False
        now = datetime.now(ZoneInfo("Europe/Moscow"))
        if "today" in filters and deadline.astimezone(now.tzinfo).date() != now.date():
            return False
        if "overdue" in filters and deadline >= now:
            return False
    return True


def _row_unread(st, app, manager_id, assigned):
    order = st.order_for_application(app.id)
    read_at = app.manager_panel.get("read_at", {}).get(str(manager_id), {}).get("customer", "")
    customer_unread = (
        sum(1 for message in st.client_messages_for_app(app.id) if message.get("at", "") > read_at)
        if assigned == manager_id
        else 0
    )
    executor_unread = 0
    if order and order.executor_telegram_id and assigned == manager_id:
        executor_unread = sum(
            1
            for message in st.executor_conversation_for(order.id, order.executor_telegram_id)
            if message.get("sender") == "executor" and not message.get("manager_read")
        )
    if app.manager_panel.get("unread", {}).get(str(manager_id)):
        customer_unread = max(1, customer_unread)
    return customer_unread + executor_unread
