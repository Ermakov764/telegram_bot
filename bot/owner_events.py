"""Privacy-bounded product telemetry and one-source campaign attribution."""

from __future__ import annotations

import hashlib
import hmac
import logging
from typing import Any

from bot.config import settings
from bot.owner_model import link_by_code, new_id, now_iso, parse_dt

log = logging.getLogger(__name__)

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


def resolve_start(st, *, telegram_id: int, payload: str, update_id: int | None = None) -> dict:
    now = now_iso()
    clean = (payload or "").strip()[:128]
    visitor = visitor_key(telegram_id) if _secret_available() else None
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
        "schema_version": 1,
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
        "is_test": False,
        "external_id": str(update_id) if update_id is not None else None,
        "properties": {"payload_kind": context.get("payload_kind"),
                       "source_kind": context.get("source_kind")},
    }
    if update_id is not None and visitor is not None:
        # Telegram message_id is unique per chat, not globally. Include the
        # pseudonymous visitor key so two customers with message_id=1 do not
        # suppress each other's start event or campaign attribution. Without a
        # secret we cannot safely distinguish visitors, so dedupe is disabled.
        duplicate = next(
            (row for row in getattr(st, "owner_events", []) or []
             if row.get("event_name") == "bot_started"
             and row.get("external_id") == str(update_id)
             and row.get("visitor_id") == visitor),
            None,
        )
        if duplicate:
            return {"event": duplicate,
                    "context": st.owner_launch_contexts.get(str(telegram_id), context)}
    st.owner_events.append(event)
    st.owner_launch_contexts[str(telegram_id)] = context
    if click and not click.get("matched_start_event_id"):
        click["matched_start_event_id"] = event["event_id"]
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
    if external_id and any(
        row.get("event_name") == event_name and row.get("external_id") == external_id
        for row in getattr(st, "owner_events", []) or []
    ):
        return None
    row = {
        "event_id": new_id(), "event_name": event_name, "schema_version": 1,
        "occurred_at": occurred_at or now_iso(), "received_at": now_iso(),
        "origin": "domain", "visitor_id": None, "session_id": None,
        "attempt_id": request_key, "request_key": request_key, "root_order_id": order_id,
        "stage_id": stage_id, "campaign_id": None, "link_id": None, "click_id": None,
        "surface": "crm", "result": "success", "is_test": False,
        "actor_role": actor_role, "amount_kopecks": amount_kopecks,
        "external_id": external_id, "properties": _bounded_properties(properties),
    }
    st.owner_events.append(row)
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
        duplicate = next(
            (row for row in getattr(st, "owner_events", []) or []
             if row.get("event_name") == event_name and row.get("external_id") == external_id),
            None,
        )
        if duplicate:
            return {"event_id": duplicate["event_id"], "status": "duplicate"}
    parsed_occurred = parse_dt(occurred_at) or parse_dt(now_iso())
    assert parsed_occurred is not None
    row = {
        "event_id": new_id(), "event_name": event_name, "schema_version": 1,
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
    st.owner_events.append(row)
    if len(st.owner_events) > 20000:
        del st.owner_events[: len(st.owner_events) - 20000]
    st.save()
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
