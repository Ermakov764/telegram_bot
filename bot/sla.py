"""SLA timers and manager escalation chain (Doc 7)."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from bot.config import settings
from bot.pricing import param
from bot.storage import utc_now_iso

log = logging.getLogger(__name__)

KIND_LABELS = {
    "quote": "Назначение цены",
    "payment": "Проверка платежа",
    "review": "Проверка работы",
    "matching": "Поиск исполнителя",
    "final_payment": "Финальный платёж",
}
SLA_KEYS = {
    "quote": "sla.quote_minutes",
    "payment": "sla.payment_minutes",
    "review": "sla.review_minutes",
    "matching": "sla.matching_minutes",
    "final_payment": "sla.payment_minutes",
}


def _now(value: datetime | None = None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _parse(value: Any, fallback: datetime) -> datetime:
    if not value:
        return fallback
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return fallback
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _staff_ids(raw: str) -> list[int]:
    result: list[int] = []
    for item in (raw or "").split(","):
        item = item.strip()
        if item.isdigit():
            result.append(int(item))
    return result


def _recipients(store: Any, item: dict[str, Any], level: int) -> list[int]:
    managers = sorted(settings.manager_ids())
    owner = int(item.get("manager_id") or 0)
    if level == 1:
        return [uid for uid in managers if uid != owner][:1]
    if level == 2:
        admins = _staff_ids(settings.admin_telegram_ids)
        if not admins:
            admins = sorted(uid for uid, role in getattr(store, "roles", {}).items() if role == "administrator")
        return admins[:1]
    owner_id = str(getattr(settings, "superuser_telegram_id", "") or "").strip()
    return [int(owner_id)] if owner_id.isdigit() else []


def _items(store: Any, now: datetime) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for app in getattr(store, "applications", {}).values():
        if getattr(app, "status", "") in {"awaiting_price", "quote_sent"}:
            order = getattr(store, "order_for_application", lambda _id: None)(app.id)
            items.append(
                {
                    "kind": "quote",
                    "entity_type": "application",
                    "entity_id": app.id,
                    "label": f"Заявка {getattr(app, 'customer_number', '') or app.id[:8]}",
                    "started_at": getattr(app, "quote_sent_at", None) or getattr(app, "created_at", None),
                    "manager_id": getattr(order, "manager_telegram_id", None) if order else None,
                }
            )
        current = None
        if getattr(app, "payment_schedule", None):
            current = app.payment_schedule[min(getattr(app, "current_stage", 0), len(app.payment_schedule) - 1)]
        if current and current.get("payment_status") in {"awaiting_payment", "partially_paid"}:
            items.append(
                {
                    "kind": "final_payment" if current.get("before_delivery") else "payment_due",
                    "entity_type": "application",
                    "entity_id": app.id,
                    "label": f"Платёж {getattr(app, 'customer_number', '') or app.id[:8]}",
                    "started_at": current.get("activated_at") or getattr(app, "quoted_at", None),
                    "manager_id": None,
                    "payment_code": current.get("payment_code") or f"П{int(getattr(app, 'current_stage', 0)) + 1}",
                }
            )
    for task in getattr(store, "work_tasks", {}).values():
        if getattr(task, "status", "") not in {"queued", "claimed"}:
            continue
        if getattr(task, "task_type", "") != "payment_verify":
            continue
        app = getattr(store, "applications", {}).get(getattr(task, "entity_id", ""))
        items.append(
            {
                "kind": "payment",
                "entity_type": "application",
                "entity_id": getattr(task, "entity_id", ""),
                "task_id": task.id,
                "label": f"Проверка оплаты {getattr(app, 'customer_number', '') if app else getattr(task, 'entity_id', '')[:8]}",
                "started_at": getattr(task, "created_at", None),
                "manager_id": getattr(task, "claimed_by", None) or (app.manager_panel.get("owner_id") if app else None),
            }
        )
    for order in getattr(store, "orders", {}).values():
        if getattr(order, "status", "") == "quality_review":
            submissions = getattr(store, "submissions_for_order", lambda _id: [])(order.id)
            started = submissions[-1].get("submitted_at") if submissions else getattr(order, "created_at", None)
            items.append(
                {
                    "kind": "review",
                    "entity_type": "order",
                    "entity_id": order.id,
                    "label": f"Заказ {getattr(order, 'number', '') or order.id[:8]}",
                    "started_at": started,
                    "manager_id": getattr(order, "manager_telegram_id", None),
                }
            )
        if getattr(order, "status", "") == "awaiting_executor":
            items.append(
                {
                    "kind": "matching",
                    "entity_type": "order",
                    "entity_id": order.id,
                    "label": f"Заказ {getattr(order, 'number', '') or order.id[:8]}",
                    "started_at": getattr(order, "created_at", None),
                    "manager_id": getattr(order, "manager_telegram_id", None),
                }
            )
    return items


def _thresholds(store: Any, kind: str) -> list[float]:
    base = float(param(store, SLA_KEYS[kind], 20))
    admin_gap = float(param(store, "sla.admin_minutes", 5))
    owner_gap = float(param(store, "sla.superuser_minutes", 15))
    return [base, base + admin_gap, base + admin_gap + owner_gap]


def sla_payload(store: Any, entity_type: str, entity_id: str, *, now: datetime | None = None) -> list[dict[str, Any]]:
    current = _now(now)
    rows: list[dict[str, Any]] = []
    for item in _items(store, current):
        if item["entity_type"] != entity_type or item["entity_id"] != entity_id:
            continue
        if item["kind"] not in SLA_KEYS:
            continue
        started = _parse(item.get("started_at"), current)
        thresholds = _thresholds(store, item["kind"])
        elapsed = max(0.0, (current - started).total_seconds() / 60)
        state = (getattr(store, "sla_state", {}) or {}).get(_state_key(item), {})
        rows.append(
            {
                "kind": item["kind"],
                "label": KIND_LABELS.get(item["kind"], item["kind"]),
                "started_at": started.isoformat(),
                "elapsed_minutes": round(elapsed, 1),
                "sla_minutes": thresholds[0],
                "remaining_minutes": round(thresholds[0] - elapsed, 1),
                "breached": elapsed >= thresholds[0],
                "escalation_level": int(state.get("level") or 0),
                "next_escalation_in_minutes": round(thresholds[min(int(state.get("level") or 0), 2)] - elapsed, 1),
            }
        )
    return rows


def _state_key(item: dict[str, Any]) -> str:
    return (
        f"{item['kind']}:{item['entity_type']}:{item['entity_id']}:"
        f"{item.get('task_id', '')}:{item.get('payment_code', '')}"
    )


async def _send(bot: Any, user_id: int, text: str) -> bool:
    if not user_id or bot is None:
        return False
    try:
        await bot.send_message(user_id, text)
        return True
    except Exception:
        log.exception("SLA notification failed for %s", user_id)
        return False


async def run_sla_tick(bot: Any, store: Any, now: datetime | None = None) -> list[dict[str, Any]]:
    current = _now(now)
    state_map = getattr(store, "sla_state", None)
    if state_map is None:
        state_map = {}
        setattr(store, "sla_state", state_map)
    events: list[dict[str, Any]] = []
    for item in _items(store, current):
        if item["kind"] not in SLA_KEYS:
            continue
        started = _parse(item.get("started_at"), current)
        thresholds = _thresholds(store, item["kind"])
        elapsed = max(0.0, (current - started).total_seconds() / 60)
        key = _state_key(item)
        state = dict(state_map.get(key) or {"level": 0, "events": []})
        level = int(state.get("level") or 0)
        changed = False
        while level < 3 and elapsed >= thresholds[level]:
            next_level = level + 1
            recipients = _recipients(store, item, next_level)
            label = KIND_LABELS.get(item["kind"], item["kind"])
            text = (
                f"⏰ SLA: {label} · {item.get('label') or item['entity_id'][:8]}\n"
                f"Просрочено на {int(elapsed - thresholds[level])} мин. "
                f"Эскалация уровня {next_level}."
            )
            delivered = []
            if not recipients:
                # Do not burn an escalation level when nobody is configured yet.
                break
            for uid in recipients:
                if await _send(bot, uid, text):
                    delivered.append(uid)
            if not delivered:
                break
            event = {
                "kind": item["kind"],
                "entity_type": item["entity_type"],
                "entity_id": item["entity_id"],
                "level": next_level,
                "elapsed_minutes": round(elapsed, 1),
                "recipients": delivered,
                "at": utc_now_iso(),
            }
            state.setdefault("events", []).append(event)
            events.append(event)
            level = next_level
            changed = True
        state["level"] = level
        state["last_elapsed"] = round(elapsed, 1)
        state["updated_at"] = utc_now_iso()
        state_map[key] = state
        if changed:
            from bot.audit import record_audit

            record_audit(
                store,
                action="sla.escalated",
                entity_type=item["entity_type"],
                entity_id=item["entity_id"],
                actor_role="system",
                new_value={"kind": item["kind"], "level": level},
                source="sla",
            )
    if events:
        store.save()
    return events

