"""Shared state, audit and metric contracts for the owner Mini App."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo



OWNER_SETTINGS_DEFAULTS: dict[str, Any] = {
    "timezone": "Europe/Moscow",
    "observation_days": 30,
    "min_sample": 30,
    "conversion_delta_pp": 5.0,
    "low_margin_percent": 20.0,
    "report_ttl_days": 7,
    "telemetry_retention_days": 180,
    "analytics_aggregate_retention_days": 3650,
    "finance_retention_days": 3650,
    "notifications_enabled": False,
}

OWNER_SETTINGS_LABELS = {
    "timezone": "Часовой пояс отчётности",
    "observation_days": "Окно наблюдения когорты, дней",
    "min_sample": "Минимальная выборка сигнала",
    "conversion_delta_pp": "Порог изменения конверсии, п.п.",
    "low_margin_percent": "Порог низкой маржи, %",
    "report_ttl_days": "Срок хранения отчёта, дней",
    "telemetry_retention_days": "Хранение сырых событий аналитики, дней",
    "analytics_aggregate_retention_days": "Хранение суточных агрегатов аналитики, дней",
    "finance_retention_days": "Хранение финансовых фактов, дней",
    "notifications_enabled": "Сигналы владельцу в Telegram",
}

FINANCE_TYPES = {
    "customer_receipt": "Поступление",
    "customer_refund": "Возврат",
    "executor_payout": "Выплата исполнителю",
    "manager_payout": "Выплата менеджеру",
    "advertising_payment": "Оплата рекламы",
    "other_actual_expense": "Прочий расход",
    "correction": "Корректировка",
}

METRIC_VERSION = "1.1"


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def now_iso() -> str:
    return now_utc().isoformat()


def new_id(prefix: str = "") -> str:
    value = uuid4().hex
    return f"{prefix}{value}" if prefix else value


def parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def parse_day(value: Any, default: date) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return default


def period(
    date_from: str | None,
    date_to: str | None,
    timezone_name: str | None = None,
    *, data_store=None,
) -> tuple[datetime, datetime, str]:
    """Calendar period [from, to_exclusive) in the owner's timezone."""
    from bot import storage

    settings = settings_document(data_store if data_store is not None else storage.store)
    tz_name = (timezone_name or settings["timezone"] or "Europe/Moscow").strip()
    try:
        zone = ZoneInfo(tz_name)
    except Exception:
        tz_name = "Europe/Moscow"
        zone = ZoneInfo(tz_name)
    today = datetime.now(zone).date()
    start_day = parse_day(date_from, today.replace(day=1))
    end_day = parse_day(date_to, today + timedelta(days=1))
    if end_day <= start_day:
        end_day = start_day + timedelta(days=1)
    start = datetime.combine(start_day, time.min, tzinfo=zone).astimezone(timezone.utc)
    end = datetime.combine(end_day, time.min, tzinfo=zone).astimezone(timezone.utc)
    return start, end, tz_name


def in_period(value: Any, start: datetime, end: datetime) -> bool:
    parsed = parse_dt(value)
    return bool(parsed and start <= parsed < end)


def money_rub(value: int | float | None) -> float:
    return round((value or 0) / 100, 2)


def metric(
    metric_id: str,
    label: str,
    value: Any,
    *,
    unit: str = "count",
    numerator: int | float | None = None,
    denominator: int | float | None = None,
    sample_size: int | None = None,
    quality: str = "complete",
    quality_reason: str | None = None,
    definition: str = "",
    drilldown: str | None = None,
    data_from: str | None = None,
    as_of: str | None = None,
) -> dict[str, Any]:
    return {
        "metric_id": metric_id,
        "label": label,
        "value": value,
        "unit": unit,
        "numerator": numerator,
        "denominator": denominator,
        "sample_size": sample_size,
        "quality": quality,
        "quality_reason": quality_reason,
        "definition": definition,
        "drilldown_ref": drilldown,
        "data_from": data_from,
        "as_of": as_of or now_iso(),
        "metric_version": METRIC_VERSION,
    }


def percent(numerator: int | float, denominator: int | float) -> float | None:
    if not denominator:
        return None
    return round(float(numerator) * 100.0 / float(denominator), 2)


def settings_document(st) -> dict[str, Any]:
    current = dict(getattr(st, "owner_settings", {}) or {})
    version = int(current.get("_version", 0) or 0)
    values = {**OWNER_SETTINGS_DEFAULTS}
    for key in OWNER_SETTINGS_DEFAULTS:
        if key in current:
            values[key] = current[key]
    values["_version"] = version
    return values


def settings_public(st) -> dict[str, Any]:
    doc = settings_document(st)
    return {key: value for key, value in doc.items() if not key.startswith("_")}


def settings_audit(st) -> list[dict[str, Any]]:
    return list(reversed(list(getattr(st, "owner_settings_audit", []) or [])[-50:]))


def audit(
    st,
    *,
    actor_id: int,
    active_role: str,
    action: str,
    entity_type: str,
    entity_id: str = "",
    reason: str = "",
    before: dict | None = None,
    after: dict | None = None,
    result: str = "success",
    correlation_id: str = "",
) -> dict[str, Any]:
    row = {
        "event_id": new_id(),
        "actor_id": actor_id,
        "active_role": active_role,
        "action": action,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "reason": reason[:500],
        "before": before or {},
        "after": after or {},
        "result": result,
        "correlation_id": correlation_id or new_id(),
        "occurred_at": now_iso(),
    }
    rows = getattr(st, "owner_audit", None)
    if rows is None:
        rows = []
        st.owner_audit = rows
    rows.append(row)
    if len(rows) > 10000:
        del rows[: len(rows) - 10000]
    return row


def staff_name(telegram_id: int | None) -> str:
    if not telegram_id:
        return "Не назначен"
    return f"Сотрудник {telegram_id}"


def manager_ids(st) -> list[int]:
    from bot.config import settings
    from bot.staff_registry import staff_ids_for_role

    ids: set[int] = set()
    try:
        ids |= set(settings.manager_ids())
    except Exception:
        pass
    try:
        ids |= set(staff_ids_for_role("manager"))
    except Exception:
        pass
    for app in getattr(st, "applications", {}).values():
        owner_id = (getattr(app, "manager_panel", {}) or {}).get("owner_id")
        if owner_id:
            ids.add(int(owner_id))
    return sorted(ids)


def manager_rows(st) -> list[dict[str, Any]]:
    return [{"id": uid, "name": staff_name(uid)} for uid in manager_ids(st)]


def owner_links_base() -> str:
    from bot.config import settings

    return (settings.webapp_public_url or "").strip().rstrip("/")


def bot_start_link(code: str) -> str:
    from bot.config import settings

    username = (settings.bot_username or "").strip().lstrip("@")
    return f"https://t.me/{username}?start={code}" if username else ""


def campaigns_by_id(st) -> dict[str, dict]:
    return {str(row.get("id")): row for row in getattr(st, "owner_campaigns", []) or []}


def link_by_code(st, code: str) -> dict | None:
    for row in getattr(st, "owner_campaign_links", []) or []:
        if row.get("code") == code:
            return row
    return None


def display_source(app) -> dict[str, Any]:
    snap = (getattr(app, "manager_panel", {}) or {}).get("source_snapshot") or {}
    return {
        "kind": snap.get("source_kind") or "unknown",
        "campaign_id": snap.get("campaign_id"),
        "link_id": snap.get("link_id"),
        "captured_at": snap.get("captured_at"),
    }


def public_error(code: str, message: str, *, field_errors: dict | None = None,
                 current_version: int | None = None, retryable: bool = False) -> dict:
    return {
        "code": code,
        "message": message,
        "field_errors": field_errors or {},
        "correlation_id": new_id(),
        "current_version": current_version,
        "retryable": retryable,
    }
