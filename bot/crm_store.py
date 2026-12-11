"""PostgreSQL mirror for commercial `store.json` (§10 CRM commercial layer)."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from bot import crm_db
from bot.config import settings

log = logging.getLogger(__name__)

SNAPSHOT_ID = "commercial_v1"


def store_mirror_enabled() -> bool:
    return bool(settings.crm_use_pg_store) and crm_db.crm_pg_enabled()


def sync_payload(payload: dict) -> None:
    if not store_mirror_enabled() or crm_db.StoreSnapshotRow is None:
        return
    crm_db.init_crm_db()
    now = datetime.now(timezone.utc)
    with crm_db.session() as db:
        row = db.get(crm_db.StoreSnapshotRow, SNAPSHOT_ID)
        if row is None:
            row = crm_db.StoreSnapshotRow(id=SNAPSHOT_ID, payload=payload, store_rev=None, updated_at=now)
            db.add(row)
        else:
            row.payload = payload
            row.updated_at = now
        db.commit()


def load_payload() -> dict | None:
    if not store_mirror_enabled() or crm_db.StoreSnapshotRow is None:
        return None
    crm_db.init_crm_db()
    with crm_db.session() as db:
        row = db.get(crm_db.StoreSnapshotRow, SNAPSHOT_ID)
        if not row or not row.payload:
            return None
        return dict(row.payload)


def apply_payload_to_store(st: object, raw: dict, *, source: str = "postgresql") -> bool:
    from bot.storage import ApplicationDraft, MemoryStore, OrderDraft, WorkTask

    if not isinstance(st, MemoryStore):
        return False
    try:
        st.roles = {int(k): v for k, v in raw.get("roles", {}).items()}
        st.applications = {}
        for app in raw.get("applications", []):
            fields = set(ApplicationDraft.__dataclass_fields__)
            clean = {k: v for k, v in app.items() if k in fields}
            st.applications[app["id"]] = ApplicationDraft(**clean)
        st.orders = {}
        for row in raw.get("orders", []):
            fields = set(OrderDraft.__dataclass_fields__)
            clean = {k: v for k, v in row.items() if k in fields}
            st.orders[row["id"]] = OrderDraft(**clean)
        st.work_tasks = {}
        for t in raw.get("work_tasks", []):
            fields = set(WorkTask.__dataclass_fields__)
            clean = {k: v for k, v in t.items() if k in fields}
            st.work_tasks[t["id"]] = WorkTask(**clean)
        st.manager_inbox = raw.get("manager_inbox", [])
        st.manager_notifications = list(raw.get("manager_notifications") or [])
        st.customer_inbox = {int(k): v for k, v in raw.get("customer_inbox", {}).items()}
        st.customer_active_dialog = {int(k): v for k, v in (raw.get("customer_active_dialog") or {}).items()}
        st.customer_chat_panel = {k: int(v) for k, v in (raw.get("customer_chat_panel") or {}).items()}
        st.customer_nav_orphan = {k: int(v) for k, v in (raw.get("customer_nav_orphan") or {}).items()}
        st.customer_chat_hint = {k: int(v) for k, v in (raw.get("customer_chat_hint") or {}).items()}
        st.customer_menu_anchor = {int(k): int(v) for k, v in (raw.get("customer_menu_anchor") or {}).items()}
        st.customer_finish_plaque_mid = {int(k): int(v) for k, v in (raw.get("customer_finish_plaque_mid") or {}).items()}
        st.customer_apps_list_mid = {int(k): int(v) for k, v in (raw.get("customer_apps_list_mid") or {}).items()}
        st.customer_apps_list_extra = {
            int(k): [int(x) for x in v] for k, v in (raw.get("customer_apps_list_extra") or {}).items()
        }
        st.customer_pick_app_mid = {int(k): int(v) for k, v in (raw.get("customer_pick_app_mid") or {}).items()}
        st.manager_requisites_templates = raw.get("manager_requisites_templates", {})
        st.manager_workspace = raw.get("manager_workspace", {})
        st.manager_message_templates = raw.get("manager_message_templates", {})
        st.admin_global_macros = list(raw.get("admin_global_macros") or [])
        st.admin_disputes = list(raw.get("admin_disputes") or [])
        st.admin_owner_thread = list(raw.get("admin_owner_thread") or [])
        st.admin_executor_meta = dict(raw.get("admin_executor_meta") or {})
        st.admin_executor_invites = list(raw.get("admin_executor_invites") or [])
        st.admin_settings = dict(raw.get("admin_settings") or {})
        st.admin_settings_audit = list(raw.get("admin_settings_audit") or [])
        st.admin_notice_reads = {
            str(k): [str(x) for x in (v or [])]
            for k, v in (raw.get("admin_notice_reads") or {}).items()
        }
        st.admin_announcements = list(raw.get("admin_announcements") or [])
        st.admin_finance_notes = dict(raw.get("admin_finance_notes") or {})
        st.manager_handoffs = list(raw.get("manager_handoffs") or [])
        st.executor_paused = [int(x) for x in (raw.get("executor_paused") or [])]
        st.executor_offers = raw.get("executor_offers", [])
        st.executor_messages = raw.get("executor_messages", [])
        st.executor_payouts = raw.get("executor_payouts", [])
        st.work_submissions = raw.get("work_submissions", [])
        st.executor_submission_drafts = raw.get("executor_submission_drafts", {})
        st.owner_campaigns = list(raw.get("owner_campaigns") or [])
        st.owner_campaign_links = list(raw.get("owner_campaign_links") or [])
        st.owner_ad_clicks = list(raw.get("owner_ad_clicks") or [])
        st.owner_ad_stats = list(raw.get("owner_ad_stats") or [])
        st.owner_accruals = list(raw.get("owner_accruals") or [])
        st.owner_manager_payouts = list(raw.get("owner_manager_payouts") or [])
        st.owner_other_expenses = list(raw.get("owner_other_expenses") or [])
        st.owner_audit = list(raw.get("owner_audit") or [])
        st.owner_messages = list(raw.get("owner_messages") or [])
        st.owner_settings = dict(raw.get("owner_settings") or {})
        st.owner_settings_audit = list(raw.get("owner_settings_audit") or [])
        st.owner_reports = list(raw.get("owner_reports") or [])
        st.owner_report_templates = list(raw.get("owner_report_templates") or [])
        st.owner_events = list(raw.get("owner_events") or [])
        st.owner_backups = list(raw.get("owner_backups") or [])
        st.owner_launch_contexts = dict(raw.get("owner_launch_contexts") or {})
        st.sequences = {str(k): int(v) for k, v in (raw.get("sequences") or {}).items()}
        st.party_ids = {str(k): str(v) for k, v in (raw.get("party_ids") or {}).items()}
        st.audit_log = list(raw.get("audit_log") or [])
        st.status_history = list(raw.get("status_history") or [])
        st.task_events = list(raw.get("task_events") or [])
        st.login_view_log = list(raw.get("login_view_log") or [])
        st.file_access_logs = list(raw.get("file_access_logs") or [])
        st.settings_versions = list(raw.get("settings_versions") or [])
        st.sla_state = dict(raw.get("sla_state") or {})
        log.info("CRM store loaded from %s", source)
        return True
    except Exception:
        log.exception("CRM store hydrate failed (%s)", source)
        return False


def hydrate_memory_store(st: object) -> bool:
    if not settings.crm_store_primary:
        return False
    if settings.crm_normalized_store:
        from bot.crm_entities import load_payload as load_normalized

        raw = load_normalized()
        if raw and apply_payload_to_store(st, raw, source="postgresql-normalized"):
            return True
    raw = load_payload()
    if not raw:
        return False
    return apply_payload_to_store(st, raw, source="postgresql-snapshot")