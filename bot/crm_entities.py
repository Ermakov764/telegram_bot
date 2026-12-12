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
        app_ids = {str(a.get("id")) for a in payload.get("applications") or [] if a.get("id")}
        order_ids = {str(o.get("id")) for o in payload.get("orders") or [] if o.get("id")}
        task_ids = {str(t.get("id")) for t in payload.get("work_tasks") or [] if t.get("id")}

        for eid in db.scalars(select(crm_db.ApplicationEntity.id)).all():
            if eid not in app_ids:
                row = db.get(crm_db.ApplicationEntity, eid)
                if row:
                    db.delete(row)

        for app in payload.get("applications") or []:
            aid = str(app.get("id") or "")
            if not aid:
                continue
            row = db.get(crm_db.ApplicationEntity, aid)
            if row is None:
                db.add(
                    crm_db.ApplicationEntity(
                        id=aid,
                        customer_telegram_id=int(app.get("customer_telegram_id") or 0),
                        status=str(app.get("status") or "draft"),
                        body=dict(app),
                        updated_at=now,
                    )
                )
            else:
                row.customer_telegram_id = int(app.get("customer_telegram_id") or 0)
                row.status = str(app.get("status") or "draft")
                row.body = dict(app)
                row.updated_at = now

        for eid in db.scalars(select(crm_db.OrderEntity.id)).all():
            if eid not in order_ids:
                row = db.get(crm_db.OrderEntity, eid)
                if row:
                    db.delete(row)

        for order in payload.get("orders") or []:
            oid = str(order.get("id") or "")
            if not oid:
                continue
            row = db.get(crm_db.OrderEntity, oid)
            app_id = str(order.get("application_id") or "")
            if row is None:
                db.add(
                    crm_db.OrderEntity(
                        id=oid,
                        application_id=app_id,
                        status=str(order.get("status") or ""),
                        body=dict(order),
                        updated_at=now,
                    )
                )
            else:
                row.application_id = app_id
                row.status = str(order.get("status") or "")
                row.body = dict(order)
                row.updated_at = now

        for eid in db.scalars(select(crm_db.WorkTaskEntity.id)).all():
            if eid not in task_ids:
                row = db.get(crm_db.WorkTaskEntity, eid)
                if row:
                    db.delete(row)

        for task in payload.get("work_tasks") or []:
            tid = str(task.get("id") or "")
            if not tid:
                continue
            row = db.get(crm_db.WorkTaskEntity, tid)
            if row is None:
                db.add(
                    crm_db.WorkTaskEntity(
                        id=tid,
                        entity_id=str(task.get("entity_id") or ""),
                        status=str(task.get("status") or "queued"),
                        body=dict(task),
                        updated_at=now,
                    )
                )
            else:
                row.entity_id = str(task.get("entity_id") or "")
                row.status = str(task.get("status") or "queued")
                row.body = dict(task)
                row.updated_at = now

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