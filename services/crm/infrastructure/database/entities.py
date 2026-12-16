"""Normalized CRM entities in PostgreSQL (applications / orders / tasks + aux KV)."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from bot import crm_db
from bot.config import settings

log = logging.getLogger(__name__)

AUX_KEYS = (
    "roles",
    "manager_inbox",
    "manager_notifications",
    "customer_inbox",
    "customer_active_dialog",
    "customer_chat_panel",
    "customer_nav_orphan",
    "customer_chat_hint",
    "customer_menu_anchor",
    "customer_menu_ephemeral",
    "customer_menu_dismiss_on_nav",
    "customer_menu_badge_shown",
    "customer_finish_plaque_mid",
    "customer_apps_list_mid",
    "customer_apps_list_extra",
    "customer_pick_app_mid",
    "manager_requisites_templates",
    "manager_message_templates",
    "manager_workspace",
    "admin_global_macros",
    "admin_disputes",
    "admin_owner_thread",
    "admin_executor_meta",
    "admin_executor_invites",
    "admin_settings",
    "admin_settings_audit",
    "admin_notice_reads",
    "admin_announcements",
    "admin_finance_notes",
    "manager_handoffs",
    "executor_paused",
    "executor_offers",
    "executor_messages",
    "executor_payouts",
    "work_submissions",
    "executor_submission_drafts",
    "owner_campaigns",
    "owner_campaign_links",
    "owner_ad_clicks",
    "owner_ad_stats",
    "owner_accruals",
    "owner_manager_payouts",
    "owner_other_expenses",
    "owner_audit",
    "owner_messages",
    "owner_settings",
    "owner_settings_audit",
    "owner_reports",
    "owner_report_templates",
    "owner_events",
    "owner_backups",
    "owner_launch_contexts",
    "sequences",
    "party_ids",
    "audit_log",
    "status_history",
    "task_events",
    "login_view_log",
    "file_access_logs",
    "settings_versions",
    "sla_state",
)


def normalized_enabled() -> bool:
    return bool(settings.crm_normalized_store) and crm_db.crm_pg_enabled()


def sync_payload(payload: dict) -> None:
    if not normalized_enabled() or crm_db.ApplicationEntity is None:
        return
    select = crm_db.select
    if select is None:
        return
    crm_db.init_crm_db()
    now = datetime.now(timezone.utc)
    with crm_db.session() as db:
        _sync_entities(db, crm_db.ApplicationEntity, payload.get("applications") or [], now,
                       identity_field="customer_telegram_id", identity_default=0, default_status="draft")
        _sync_entities(db, crm_db.OrderEntity, payload.get("orders") or [], now,
                       identity_field="application_id", identity_default="", default_status="")
        _sync_entities(db, crm_db.WorkTaskEntity, payload.get("work_tasks") or [], now,
                       identity_field="entity_id", identity_default="", default_status="queued")
        for key in AUX_KEYS:
            if key not in payload:
                continue
            aux = db.get(crm_db.StoreAuxRow, key)
            if aux is None:
                db.add(crm_db.StoreAuxRow(key=key, payload=payload[key], updated_at=now))
            else:
                aux.payload = payload[key]
                aux.updated_at = now
        db.commit()


def load_payload() -> dict | None:
    if not normalized_enabled() or crm_db.ApplicationEntity is None:
        return None
    select = crm_db.select
    if select is None:
        return None
    crm_db.init_crm_db()
    with crm_db.session() as db:
        apps = db.scalars(select(crm_db.ApplicationEntity)).all()
        orders = db.scalars(select(crm_db.OrderEntity)).all()
        tasks = db.scalars(select(crm_db.WorkTaskEntity)).all()
        owner_keys = [key for key in AUX_KEYS if key.startswith("owner_")]
        has_owner_aux = any(db.get(crm_db.StoreAuxRow, key) is not None for key in owner_keys)
        if not apps and not orders and not tasks and not has_owner_aux:
            return None
        payload: dict = {
            "applications": [dict(r.body or {}) for r in apps],
            "orders": [dict(r.body or {}) for r in orders],
            "work_tasks": [dict(r.body or {}) for r in tasks],
        }
        for key in AUX_KEYS:
            row = db.get(crm_db.StoreAuxRow, key)
            if row is not None:
                payload[key] = row.payload
        payload.setdefault("roles", {})
        payload.setdefault("manager_inbox", [])
        payload.setdefault("customer_inbox", {})
        return payload

def _sync_entities(db, model, records, now, *, identity_field, identity_default, default_status):
    existing = {row.id: row for row in db.scalars(crm_db.select(model)).all()}
    identifiers = {str(record.get("id")) for record in records if record.get("id")}
    for identifier, row in existing.items():
        if identifier not in identifiers:
            db.delete(row)
    for record in records:
        identifier = str(record.get("id") or "")
        if not identifier:
            continue
        identity = type(identity_default)(record.get(identity_field) or identity_default)
        status = str(record.get("status") or default_status)
        row = existing.get(identifier)
        if row is None:
            db.add(model(id=identifier, **{identity_field: identity}, status=status,
                         body=dict(record), updated_at=now))
        elif row.body != record or getattr(row, identity_field) != identity or row.status != status:
            setattr(row, identity_field, identity)
            row.status = status
            row.body = dict(record)
            row.updated_at = now


def _upsert_entities(db, model, records, now, *, identity_field, identity_default, default_status):
    """Insert or update the given records without deleting any other rows.

    Used for scoped (partial) working sets, where the payload represents only a
    subset of the stored entities and the rest must be left untouched.
    """
    for record in records:
        identifier = str(record.get("id") or "")
        if not identifier:
            continue
        identity = type(identity_default)(record.get(identity_field) or identity_default)
        status = str(record.get("status") or default_status)
        row = db.get(model, identifier)
        if row is None:
            db.add(model(id=identifier, **{identity_field: identity}, status=status,
                         body=dict(record), updated_at=now))
        elif row.body != record or getattr(row, identity_field) != identity or row.status != status:
            setattr(row, identity_field, identity)
            row.status = status
            row.body = dict(record)
            row.updated_at = now
