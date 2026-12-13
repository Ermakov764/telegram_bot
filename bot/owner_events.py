"""Privacy-bounded product telemetry and one-source campaign attribution."""

from __future__ import annotations

import hashlib
import hmac
import logging
import time
from datetime import timedelta
from typing import Any

from bot import crm_db
from bot.event_contracts import EVENT_SCHEMA_VERSION
from bot.config import settings
from bot.owner_model import link_by_code, new_id, now_iso, now_utc, parse_dt, settings_document

log = logging.getLogger(__name__)

_INTERNAL_ROLES = {"manager", "administrator", "superuser", "executor", "ufs_admin"}
_RETENTION_INTERVAL_SECONDS = 3600
_last_retention_check = 0.0

TELEMETRY_EVENTS = {
    "miniapp_opened", "screen_opened", "menu_button_clicked", "action_started",
    "action_succeeded", "action_failed", "application_started", "application_resumed",
    "category_selected", "form_step_viewed", "form_step_completed", "form_step_back",
    "form_validation_error", "file_upload_started", "file_upload_completed",
    "file_upload_failed", "file_security_checked", "application_cancelled",
    "application_expired", "payment_details_opened", "receipt_uploaded",
    "help_requested", "feedback_prompted", "feedback_submitted", "frontend_error",
    "performance_measured", "experiment_assigned", "experiment_exposed",
}

DOMAIN_EVENTS = {
    "application_submitted", "payment_confirmed", "order_completed", "role_granted",
    "executor_payout_confirmed", "manager_payout_confirmed", "refund_completed",
}

SAFE_PROPERTY_KEYS = {
    "category_id", "step_id", "field_id", "error_code", "result", "surface",
    "screen_id", "action_id", "ui_version", "platform", "viewport_bucket",
    "duration_ms", "reason_code", "rating", "prompt_instance_id", "file_size_bucket",
    "upload_session_id", "metric_name", "campaign_id", "link_id", "click_id",
    "payload_kind", "source_kind",
}


def _secret() -> bytes:
    value = (settings.owner_analytics_secret or "").encode("utf-8")
    if not value:
        raise RuntimeError("OWNER_ANALYTICS_SECRET is required for telemetry")
    return value


def _secret_available() -> bool:
    return bool((settings.owner_analytics_secret or "").strip())


def visitor_key(telegram_id: int) -> str:
    digest = hmac.new(_secret(), str(int(telegram_id)).encode("ascii"), hashlib.sha256).hexdigest()
    return "v_" + digest[:32]


def internal_telegram_ids(st) -> set[int]:
    """Employee/test accounts that must not enter acquisition or UX metrics."""
    ids = set(settings.developer_ids())
    ids |= {int(uid) for uid, role in (getattr(st, "roles", {}) or {}).items()
            if str(role) in _INTERNAL_ROLES}
    try:
        from bot.staff_registry import all_staff_ids, staff_ids_for_role

        ids |= all_staff_ids() if settings.crm_staff_from_db else set(
            staff_ids_for_role("superuser")
        )
    except Exception:
        log.debug("Staff registry is unavailable for analytics exclusion", exc_info=True)
    return ids


def is_internal_telegram_id(st, telegram_id: int | None) -> bool:
    if not telegram_id:
        return False
    return int(telegram_id) in internal_telegram_ids(st)


def _visitor_key_or_none(telegram_id: int | None) -> str | None:
    if not telegram_id:
        return None
    try:
        return visitor_key(int(telegram_id))
    except RuntimeError:
        return None


def internal_visitor_keys(st) -> set[str]:
    return {
        key for key in (_visitor_key_or_none(uid) for uid in internal_telegram_ids(st))
        if key
    }


def _bounded_properties(raw: dict[str, Any] | None) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in (raw or {}).items():
        if key not in SAFE_PROPERTY_KEYS:
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            result[key] = str(value)[:120] if isinstance(value, str) else value
    return result


def _find_click(st, token: str) -> dict | None:
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    for click in getattr(st, "owner_ad_clicks", []) or []:
        if click.get("token_hash") == digest:
            return click
    return None


_EVENT_FIELDS = (
    "event_id", "event_name", "schema_version", "occurred_at", "received_at", "origin",
    "visitor_id", "session_id", "attempt_id", "request_key", "root_order_id", "stage_id",
    "campaign_id", "link_id", "click_id", "surface", "screen_id", "action_id", "ui_version",
    "result", "actor_role", "amount_kopecks", "is_test", "external_id", "properties",
)


def _event_row_dict(row) -> dict[str, Any]:
    return {
        "event_id": row.event_id, "event_name": row.event_name,
        "schema_version": int(row.schema_version or 1),
        "occurred_at": row.occurred_at, "received_at": row.received_at,
        "origin": row.origin, "visitor_id": row.visitor_id, "session_id": row.session_id,
        "attempt_id": row.attempt_id, "request_key": row.request_key,
        "root_order_id": row.root_order_id, "stage_id": row.stage_id,
        "campaign_id": row.campaign_id, "link_id": row.link_id, "click_id": row.click_id,
        "surface": row.surface, "screen_id": row.screen_id, "action_id": row.action_id,
        "ui_version": row.ui_version, "result": row.result, "actor_role": row.actor_role,
        "amount_kopecks": row.amount_kopecks, "is_test": bool(row.is_test),
        "external_id": row.external_id, "properties": dict(row.properties or {}),
    }


def _db_ready() -> bool:
    if crm_db.OwnerAnalyticsEventRow is None or not crm_db.crm_pg_enabled():
        return False
    try:
        crm_db.init_crm_db()
        return True
    except Exception:
        log.exception("Owner analytics PostgreSQL is unavailable")
        return False


def persist_event(row: dict[str, Any]) -> bool:
    """Persist one append-only analytics event outside the CRM JSON snapshot."""
    if not _db_ready() or not row.get("event_id"):
        return False
    try:
        with crm_db.session() as db:
            if db.get(crm_db.OwnerAnalyticsEventRow, str(row["event_id"])) is not None:
                return True
            values = {key: row.get(key) for key in _EVENT_FIELDS}
            values["event_id"] = str(values["event_id"])
            values["event_name"] = str(values.get("event_name") or "")[:64]
            values["schema_version"] = int(values.get("schema_version") or 1)
            values["occurred_at"] = (parse_dt(values.get("occurred_at")) or now_utc()).isoformat()
            values["received_at"] = (parse_dt(values.get("received_at")) or now_utc()).isoformat()
            values["origin"] = str(values.get("origin") or "unknown")[:16]
            if values.get("visitor_id"):
                values["visitor_id"] = str(values["visitor_id"])[:64]
            values["properties"] = dict(values.get("properties") or {})
            values["is_test"] = bool(values.get("is_test"))
            db.add(crm_db.OwnerAnalyticsEventRow(**values))
            db.commit()
        return True
    except Exception:
        log.exception("Owner analytics event persistence failed")
        return False


def load_events_for_period(start, end, *, limit: int | None = None) -> list[dict[str, Any]]:
    if not _db_ready():
        return []
    try:
        stmt = (
            crm_db.select(crm_db.OwnerAnalyticsEventRow)
            .where(
                crm_db.OwnerAnalyticsEventRow.occurred_at >= start.isoformat(),
                crm_db.OwnerAnalyticsEventRow.occurred_at < end.isoformat(),
            )
            .order_by(crm_db.OwnerAnalyticsEventRow.occurred_at)
        )
        if limit:
            stmt = stmt.limit(limit)
        with crm_db.session() as db:
            return [_event_row_dict(row) for row in db.scalars(stmt).all()]
    except Exception:
        log.exception("Owner analytics event load failed")
        return []


def find_event(st, *, event_name: str, external_id: str,
               visitor_id: str | None = None) -> dict[str, Any] | None:
    """Idempotency lookup across the cache and the append-only PostgreSQL table."""
    for row in getattr(st, "owner_events", []) or []:
        if row.get("event_name") != event_name or row.get("external_id") != external_id:
            continue
        if visitor_id is None or row.get("visitor_id") == visitor_id:
            return row
    if not _db_ready():
        return None
    try:
        stmt = crm_db.select(crm_db.OwnerAnalyticsEventRow).where(
            crm_db.OwnerAnalyticsEventRow.event_name == event_name,
            crm_db.OwnerAnalyticsEventRow.external_id == external_id,
        )
        if visitor_id is not None:
            stmt = stmt.where(crm_db.OwnerAnalyticsEventRow.visitor_id == visitor_id)
        with crm_db.session() as db:
            row = db.scalars(stmt.limit(1)).first()
            return _event_row_dict(row) if row else None
    except Exception:
        log.exception("Owner analytics idempotency lookup failed")
        return None


def _merge_events(*groups: list[dict[str, Any]], limit: int | None = None) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for group in groups:
        for row in group:
            event_id = str(row.get("event_id") or "")
            if event_id:
                merged[event_id] = row
    rows = sorted(merged.values(), key=lambda row: str(row.get("occurred_at") or ""))
    return rows[-limit:] if limit else rows


def events_for_period(st, start, end) -> list[dict[str, Any]]:
    """Return period events from PostgreSQL plus the in-process fallback cache."""
    memory = [
        row for row in getattr(st, "owner_events", []) or []
        if (parsed := parse_dt(row.get("occurred_at"))) and start <= parsed < end
    ]
    from bot import storage as storage_module

    if st is not getattr(storage_module, "store", None) or not _db_ready():
        return _merge_events(memory)
    return _merge_events(memory, load_events_for_period(start, end))


def _append_event(st, row: dict[str, Any]) -> None:
    st.owner_events.append(row)
    if len(st.owner_events) > 20000:
        del st.owner_events[: len(st.owner_events) - 20000]
    persist_event(row)


def hydrate_events(st) -> None:
    """Load the recent raw-event cache from PostgreSQL and backfill legacy JSON."""
    if not _db_ready():
        return
    try:
        with crm_db.session() as db:
            existing = db.scalar(
                crm_db.select(crm_db.func.count()).select_from(crm_db.OwnerAnalyticsEventRow)
            ) or 0
        if not existing:
            for row in list(getattr(st, "owner_events", []) or [])[-20000:]:
                persist_event(row)
        retention_days = int(settings_document(st).get("telemetry_retention_days") or 180)
        since = now_utc() - timedelta(days=retention_days)
        persisted = load_events_for_period(since, now_utc() + timedelta(minutes=5), limit=50000)
        merged = _merge_events(list(getattr(st, "owner_events", []) or []), persisted,
                               limit=20000)
        if merged:
            st.owner_events = merged
        apply_retention(st, force=True)
    except Exception:
        log.exception("Owner analytics cache hydration failed")


def rebuild_daily_aggregates() -> int:
    """Upsert daily event/visitor aggregates for all currently retained raw events."""
    if not _db_ready():
        return 0
    row_model = crm_db.OwnerAnalyticsEventRow
    day = crm_db.func.substr(row_model.occurred_at, 1, 10)
    campaign = crm_db.func.coalesce(row_model.campaign_id, "")
    version = crm_db.func.coalesce(row_model.ui_version, "")
    stmt = (
        crm_db.select(
            day.label("day"), row_model.event_name, row_model.origin,
            campaign.label("campaign_id"), version.label("ui_version"),
            crm_db.func.count().label("event_count"),
            crm_db.func.count(crm_db.func.distinct(row_model.visitor_id)).label("visitor_count"),
        )
        .where(row_model.is_test.is_(False))
        .group_by(day, row_model.event_name, row_model.origin, campaign, version)
    )
    try:
        with crm_db.session() as db:
            rows = db.execute(stmt).all()
            days = {str(row.day) for row in rows}
            if days:
                db.execute(
                    crm_db.delete(crm_db.OwnerAnalyticsDailyRow)
                    .where(crm_db.OwnerAnalyticsDailyRow.day.in_(days))
                )
            generated_at = now_iso()
            for row in rows:
                db.add(crm_db.OwnerAnalyticsDailyRow(
                    day=str(row.day), event_name=str(row.event_name),
                    origin=str(row.origin), campaign_id=str(row.campaign_id or ""),
                    ui_version=str(row.ui_version or ""),
                    event_count=int(row.event_count or 0),
                    visitor_count=int(row.visitor_count or 0),
                    generated_at=generated_at,
                ))
            db.commit()
        return len(rows)
    except Exception:
        log.exception("Owner analytics daily aggregation failed")
        return 0


def apply_retention(st, *, force: bool = False) -> dict[str, Any]:
    """Aggregate, then delete raw events older than the configured retention."""
    global _last_retention_check
    now_monotonic = time.monotonic()
    if not force and now_monotonic - _last_retention_check < _RETENTION_INTERVAL_SECONDS:
        return {"skipped": True}
    _last_retention_check = now_monotonic
    policy = settings_document(st)
    raw_days = int(policy.get("telemetry_retention_days") or 180)
    aggregate_days = int(policy.get("analytics_aggregate_retention_days") or 3650)
    cutoff = now_utc() - timedelta(days=raw_days)
    aggregate_cutoff_day = (now_utc() - timedelta(days=aggregate_days)).date().isoformat()
    aggregates = rebuild_daily_aggregates() if _db_ready() else 0
    deleted = 0
    try:
        if _db_ready():
            with crm_db.session() as db:
                result = db.execute(
                    crm_db.delete(crm_db.OwnerAnalyticsEventRow)
                    .where(crm_db.OwnerAnalyticsEventRow.occurred_at < cutoff.isoformat())
                )
                deleted = int(result.rowcount or 0)
                db.execute(
                    crm_db.delete(crm_db.OwnerAnalyticsDailyRow)
                    .where(crm_db.OwnerAnalyticsDailyRow.day < aggregate_cutoff_day)
                )
                db.commit()
    except Exception:
        log.exception("Owner analytics raw retention failed")
    kept = [
        row for row in getattr(st, "owner_events", []) or []
        if (parsed := parse_dt(row.get("occurred_at"))) and parsed >= cutoff
    ]
    st.owner_events = kept[-20000:]
    return {
        "aggregate_rows": aggregates, "deleted_raw_events": deleted,
        "raw_retention_days": raw_days, "aggregate_retention_days": aggregate_days,
        "cutoff": cutoff.isoformat(),
    }


def resolve_start(st, *, telegram_id: int, payload: str, update_id: int | None = None) -> dict:
    now = now_iso()
    clean = (payload or "").strip()[:128]
    visitor = visitor_key(telegram_id) if _secret_available() else None
    internal = is_internal_telegram_id(st, telegram_id)
    context = {
        "source_kind": "direct", "campaign_id": None, "link_id": None,
        "click_id": None, "captured_at": now, "payload_kind": "none",
    }
    click = None
    if clean and not clean.startswith("staff_"):
        code = clean[:64]
        link = link_by_code(st, code)
        if link and link.get("state") == "active":
            context.update(source_kind="campaign", campaign_id=link.get("campaign_id"),
                           link_id=link.get("id"), payload_kind="campaign_code")
        else:
            campaign = next(
                (row for row in getattr(st, "owner_campaigns", []) or []
                 if row.get("code") == code and row.get("state") in {"active", "paused"}),
                None,
            )
            if campaign:
                context.update(source_kind="campaign", campaign_id=campaign.get("id"),
                               payload_kind="campaign_code")
            else:
                click = _find_click(st, clean)
                if click and click.get("classification") == "eligible":
                    context.update(source_kind="campaign", campaign_id=click.get("campaign_id"),
                                   link_id=click.get("link_id"), click_id=click.get("id"),
                                   payload_kind="click_token")
                elif clean:
                    context.update(source_kind="unknown", payload_kind="invalid")
    event = {
        "event_id": new_id(),
        "event_name": "bot_started",
        "schema_version": EVENT_SCHEMA_VERSION,
        "occurred_at": now,
        "received_at": now,
        "origin": "bot",
        "visitor_id": visitor,
        "session_id": None,
        "attempt_id": None,
        "request_key": None,
        "campaign_id": context.get("campaign_id"),
        "link_id": context.get("link_id"),
        "click_id": context.get("click_id"),
        "surface": "telegram_bot",
        "result": "success",
        "is_test": internal,
        "external_id": str(update_id) if update_id is not None else None,
        "properties": {"payload_kind": context.get("payload_kind"),
                       "source_kind": context.get("source_kind")},
    }
    if update_id is not None and visitor is not None:
        # Telegram message_id is unique per chat, not globally. Include the
        # pseudonymous visitor key so two customers with message_id=1 do not
        # suppress each other's start event or campaign attribution. Without a
        # secret we cannot safely distinguish visitors, so dedupe is disabled.
        duplicate = find_event(
            st, event_name="bot_started", external_id=str(update_id), visitor_id=visitor,
        )
        if duplicate:
            return {"event": duplicate,
                    "context": st.owner_launch_contexts.get(str(telegram_id), context)}
    _append_event(st, event)
    st.owner_launch_contexts[str(telegram_id)] = context
    if click and not click.get("matched_start_event_id"):
        click["matched_start_event_id"] = event["event_id"]
        if internal:
            click["is_test"] = True
    st.save()
    return {"event": event, "context": context}


def capture_source_snapshot(st, app) -> dict:
    context = dict((getattr(st, "owner_launch_contexts", {}) or {}).get(str(app.customer_telegram_id)) or {})
    if not context:
        context = {"source_kind": "unknown", "captured_at": now_iso()}
    context["reason"] = "first_submit"
    (app.manager_panel or {}).setdefault("source_snapshot", context)
    st.owner_launch_contexts.pop(str(app.customer_telegram_id), None)
    return context


def record_domain_event(
    st,
    *,
    event_name: str,
    request_key: str | None = None,
    order_id: str | None = None,
    stage_id: str | None = None,
    occurred_at: str | None = None,
    amount_kopecks: int | None = None,
    actor_role: str | None = None,
    properties: dict[str, Any] | None = None,
    external_id: str | None = None,
) -> dict | None:
    """Authoritative facts are emitted by CRM code, never by the frontend collector."""
    if event_name not in DOMAIN_EVENTS:
        raise ValueError("not a domain event")
    if external_id and find_event(st, event_name=event_name, external_id=external_id):
        return None
    row = {
        "event_id": new_id(), "event_name": event_name, "schema_version": EVENT_SCHEMA_VERSION,
        "occurred_at": occurred_at or now_iso(), "received_at": now_iso(),
        "origin": "domain", "visitor_id": None, "session_id": None,
        "attempt_id": request_key, "request_key": request_key, "root_order_id": order_id,
        "stage_id": stage_id, "campaign_id": None, "link_id": None, "click_id": None,
        "surface": "crm", "result": "success", "is_test": False,
        "actor_role": actor_role, "amount_kopecks": amount_kopecks,
        "external_id": external_id, "properties": _bounded_properties(properties),
    }
    _append_event(st, row)
    return row


def record_product_event(
    st,
    *,
    telegram_id: int,
    event_name: str,
    properties: dict[str, Any] | None = None,
    occurred_at: str | None = None,
    session_id: str | None = None,
    attempt_id: str | None = None,
    request_key: str | None = None,
    screen_id: str | None = None,
    action_id: str | None = None,
    ui_version: str | None = None,
    result: str | None = None,
    is_test: bool = False,
    external_id: str | None = None,
) -> dict:
    if event_name in DOMAIN_EVENTS or event_name not in TELEMETRY_EVENTS:
        raise ValueError("domain events are accepted only from the CRM service")
    if not _secret_available():
        raise RuntimeError("OWNER_ANALYTICS_SECRET is not configured")
    if external_id:
        duplicate = find_event(st, event_name=event_name, external_id=external_id)
        if duplicate:
            return {"event_id": duplicate["event_id"], "status": "duplicate"}
    parsed_occurred = parse_dt(occurred_at) or parse_dt(now_iso())
    assert parsed_occurred is not None
    row = {
        "event_id": new_id(), "event_name": event_name, "schema_version": EVENT_SCHEMA_VERSION,
        "occurred_at": parsed_occurred.isoformat(), "received_at": now_iso(),
        "origin": "miniapp", "visitor_id": visitor_key(telegram_id),
        "session_id": (session_id or "")[:80] or None,
        "attempt_id": (attempt_id or "")[:80] or None,
        "request_key": (request_key or "")[:80] or None,
        "campaign_id": None, "link_id": None, "click_id": None,
        "surface": "telegram_miniapp", "screen_id": (screen_id or "")[:80] or None,
        "action_id": (action_id or "")[:80] or None, "ui_version": (ui_version or "")[:40] or None,
        "result": (result or "")[:30] or None, "is_test": bool(is_test),
        "external_id": (external_id or "")[:100] or None,
        "properties": _bounded_properties(properties),
    }
    _append_event(st, row)
    st.save()
    apply_retention(st)
    return {"event_id": row["event_id"], "status": "accepted"}


def track_product_event(
    st,
    *,
    telegram_id: int,
    event_name: str,
    attempt_id: str | None = None,
    session_id: str | None = None,
    screen_id: str | None = None,
    action_id: str | None = None,
    properties: dict[str, Any] | None = None,
    ui_version: str = "bot_v1",
    result: str | None = None,
) -> dict | None:
    """Best-effort product telemetry from server-side flows.

    Telemetry must never block a customer/manager action. Missing configuration
    is treated as disabled collection, while invalid event names are logged.
    """
    if not _secret_available():
        return None
    try:
        return record_product_event(
            st, telegram_id=telegram_id, event_name=event_name,
            attempt_id=attempt_id, session_id=session_id, screen_id=screen_id,
            action_id=action_id, properties=properties, ui_version=ui_version,
            result=result, external_id=None,
        )
    except (RuntimeError, ValueError) as exc:
        log.warning("Product telemetry skipped: %s", exc)
        return None
