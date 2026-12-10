"""In-memory хранилище для тестового бота (без PostgreSQL)."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DATA_FILE = DATA_DIR / "store.json"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_conversation_msg_id() -> str:
    return uuid4().hex[:16]


@dataclass
class ApplicationDraft:
    id: str
    customer_telegram_id: int
    work_type_code: str = ""
    work_type_name: str = ""
    topic: str = ""
    description: str = ""
    discipline: str = ""
    customer_deadline_at: str | None = None
    work_details: dict[str, Any] = field(default_factory=dict)
    detailed_form: bool = False
    parts_count: int = 0
    status: str = "draft"
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    forum_chat_id: int | None = None
    forum_thread_id: int | None = None
    forum_topic_closed: bool = False
    forum_inbox_message_id: int | None = None
    customer_unread_manager: int = 0
    customer_notify_message_id: int | None = None
    draft_attachments: list[dict[str, Any]] = field(default_factory=list)
    payment_receipt: dict[str, Any] | None = None
    payment_receipt_version: str = ""
    price_rub: int | None = None
    payment_requisites: str = ""
    quoted_at: str | None = None
    payment_reject_note: str | None = None
    payment_reject_history: list[dict[str, Any]] = field(default_factory=list)
    payment_stages: list[dict[str, Any]] = field(default_factory=list)
    current_stage: int = 0
    reminder_flags: dict[str, str] = field(default_factory=dict)
    manager_panel: dict[str, Any] = field(default_factory=dict)

    def customer_requisites(self) -> str:
        template = self.manager_panel.get("requisites_template") or self.payment_requisites or ""
        replacements = {
            "{amount}": str(self.amount_due() or ""),
            "{order}": self.id[:8],
            "{customer}": self.manager_panel.get("customer_name") or str(self.customer_telegram_id),
        }
        for key, value in replacements.items():
            template = template.replace(key, value)
        return template.strip()

    def amount_due(self) -> int | None:
        if self.payment_stages:
            return self.payment_stages[self.current_stage]["amount_rub"]
        return self.price_rub


@dataclass
class OrderDraft:
    id: str
    application_id: str
    customer_telegram_id: int
    work_type_code: str = ""
    work_type_name: str = ""
    topic: str = ""
    description: str = ""
    parts_count: int = 0
    status: str = "awaiting_executor"
    manager_telegram_id: int | None = None
    executor_telegram_id: int | None = None
    created_at: str = field(default_factory=utc_now_iso)
    deadline_at: str | None = None
    reminder_flags: dict[str, str] = field(default_factory=dict)
    executor_accepted_at: str | None = None
    executor_acceptance_seen: bool = True
    executor_notice_message_id: int | None = None
    review_deadline_at: str | None = None
    review_notice_pending: bool = False
    customer_accepted_at: str | None = None
    review_requested_at: str | None = None
    review_delivery_token: str | None = None
    review_opened_token: str | None = None
    review_opened_indices: list[int] = field(default_factory=list)
    review_opened_slots: list[int] = field(default_factory=list)
    revision_events: list[dict[str, Any]] = field(default_factory=list)
    executor_payout_kopecks: int | None = None
    disputes: list[dict[str, Any]] = field(default_factory=list)
    reassignment_reason: str = ""
    reassignment_requested_at: str | None = None
    reassignment_notice_pending: bool = False
    resume_notice_pending: bool = False
    reassignment_updates: list[dict[str, Any]] = field(default_factory=list)
    previous_executor_ids: list[int] = field(default_factory=list)
    assignment_version: int = 0
    cancel_request: dict[str, Any] | None = None
    refund: dict[str, Any] | None = None


@dataclass
class WorkTask:
    id: str
    task_type: str
    entity_type: str
    entity_id: str
    priority: int = 0
    status: str = "queued"
    claimed_by: int | None = None
    preview: str = ""
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)


class MemoryStore:
    def __init__(self) -> None:
        self.roles: dict[int, str] = {}
        self.executor_paused: list[int] = []
        self.applications: dict[str, ApplicationDraft] = {}
        self.orders: dict[str, OrderDraft] = {}
        self.work_tasks: dict[str, WorkTask] = {}
        self.manager_inbox: list[dict[str, Any]] = []
        self.customer_inbox: dict[int, list[dict[str, Any]]] = {}
        self.customer_active_dialog: dict[int, str] = {}
        self.customer_chat_panel: dict[str, int] = {}
        self.customer_nav_orphan: dict[str, int] = {}
        self.customer_chat_hint: dict[str, int] = {}
        self.customer_menu_anchor: dict[int, int] = {}
        self.customer_menu_ephemeral: dict[int, bool] = {}
        self.customer_menu_dismiss_on_nav: dict[int, bool] = {}
        self.customer_finish_plaque_mid: dict[int, int] = {}
        self.customer_menu_badge_shown: dict[int, int] = {}
        self.customer_apps_list_mid: dict[int, int] = {}
        self.customer_apps_list_extra: dict[int, list[int]] = {}
        self.customer_pick_app_mid: dict[int, int] = {}
        self.manager_requisites_templates: dict[str, list[dict[str, Any]]] = {}
        self.manager_workspace: dict[str, dict[str, Any]] = {}
        self.manager_message_templates: dict[str, list[dict[str, Any]]] = {}
        self.admin_global_macros: list[dict[str, Any]] = []
        self.admin_disputes: list[dict[str, Any]] = []
        self.admin_owner_thread: list[dict[str, Any]] = []
        self.admin_executor_meta: dict[str, dict[str, Any]] = {}
        self.admin_executor_invites: list[dict[str, Any]] = []
        self.admin_settings: dict[str, Any] = {}
        self.admin_announcements: list[dict[str, Any]] = []
        self.admin_finance_notes: dict[str, str] = {}
        self.executor_offers: list[dict[str, Any]] = []
        self.executor_messages: list[dict[str, Any]] = []
        self.executor_payouts: list[dict[str, Any]] = []
        self.work_submissions: list[dict[str, Any]] = []
        self.executor_submission_drafts: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        try:
            from bot.crm_store import hydrate_memory_store

            if hydrate_memory_store(self):
                self._migrate_work_tasks()
                self._migrate_payment_verify_receipts()
                self._migrate_orders_from_applications()
                self._migrate_order_managers()
                self._migrate_executor_acceptance()
                self._migrate_quote_payment_fields()
                return
        except Exception:
            pass
        if not DATA_FILE.exists():
            return
        try:
            raw = json.loads(DATA_FILE.read_text(encoding="utf-8"))
            self.manager_workspace = raw.get("manager_workspace", {})
            self.roles = {int(k): v for k, v in raw.get("roles", {}).items()}
            for app in raw.get("applications", []):
                fields = set(ApplicationDraft.__dataclass_fields__)
                clean = {k: v for k, v in app.items() if k in fields}
                self.applications[app["id"]] = ApplicationDraft(**clean)
            for row in raw.get("orders", []):
                fields = set(OrderDraft.__dataclass_fields__)
                clean = {k: v for k, v in row.items() if k in fields}
                self.orders[row["id"]] = OrderDraft(**clean)
            for t in raw.get("work_tasks", []):
                fields = set(WorkTask.__dataclass_fields__)
                clean = {k: v for k, v in t.items() if k in fields}
                self.work_tasks[t["id"]] = WorkTask(**clean)
            self.manager_inbox = raw.get("manager_inbox", [])
            self.customer_inbox = {
                int(k): v for k, v in raw.get("customer_inbox", {}).items()
            }
            self.customer_active_dialog = {
                int(k): v
                for k, v in (raw.get("customer_active_dialog") or {}).items()
            }
            self.customer_chat_panel = {
                k: int(v) for k, v in (raw.get("customer_chat_panel") or {}).items()
            }
            self.customer_nav_orphan = {
                k: int(v) for k, v in (raw.get("customer_nav_orphan") or {}).items()
            }
            self.customer_chat_hint = {
                k: int(v) for k, v in (raw.get("customer_chat_hint") or {}).items()
            }
            self.customer_menu_anchor = {
                int(k): int(v)
                for k, v in (raw.get("customer_menu_anchor") or {}).items()
            }
            self.customer_finish_plaque_mid = {
                int(k): int(v)
                for k, v in (raw.get("customer_finish_plaque_mid") or {}).items()
            }
            self.customer_apps_list_mid = {
                int(k): int(v)
                for k, v in (raw.get("customer_apps_list_mid") or {}).items()
            }
            self.customer_apps_list_extra = {
                int(k): [int(x) for x in v]
                for k, v in (raw.get("customer_apps_list_extra") or {}).items()
            }
            self.customer_pick_app_mid = {
                int(k): int(v)
                for k, v in (raw.get("customer_pick_app_mid") or {}).items()
            }
            self.manager_requisites_templates = raw.get(
                "manager_requisites_templates"
            ) or {}
            self.manager_message_templates = raw.get(
                "manager_message_templates"
            ) or {}
            self.admin_global_macros = list(raw.get("admin_global_macros") or [])
            self.admin_disputes = list(raw.get("admin_disputes") or [])
            self.admin_owner_thread = list(raw.get("admin_owner_thread") or [])
            self.admin_executor_meta = dict(raw.get("admin_executor_meta") or {})
            self.admin_executor_invites = list(raw.get("admin_executor_invites") or [])
            self.admin_settings = dict(raw.get("admin_settings") or {})
            self.admin_announcements = list(raw.get("admin_announcements") or [])
            self.admin_finance_notes = dict(raw.get("admin_finance_notes") or {})
            self.executor_paused = [int(x) for x in (raw.get("executor_paused") or [])]
            self.executor_offers = list(raw.get("executor_offers") or [])
            self.executor_messages = list(raw.get("executor_messages") or [])
            self.executor_payouts = list(raw.get("executor_payouts") or [])
            self.work_submissions = list(raw.get("work_submissions") or [])
            self.executor_submission_drafts = dict(raw.get("executor_submission_drafts") or {})
        except (json.JSONDecodeError, TypeError, KeyError):
            pass
        self._migrate_work_tasks()
        self._migrate_payment_verify_receipts()
        self._migrate_orders_from_applications()
        self._migrate_order_managers()
        self._migrate_executor_acceptance()
        # Ожидающие ответа предложения должны переживать перезапуск.
        self._migrate_quote_payment_fields()

    def _migrate_executor_acceptance(self) -> None:
        changed = False
        for offer in self.executor_offers:
            if offer.get("status") != "accepted":
                continue
            order = self.orders.get(offer.get("order_id", ""))
            if not order or order.executor_accepted_at or order.executor_telegram_id != offer.get("executor_telegram_id") or order.status in self._TERMINAL_ORDER_STATUSES:
                continue
            order.executor_accepted_at = offer.get("responded_at") or offer.get("created_at") or utc_now_iso()
            order.executor_acceptance_seen = False
            changed = True
        if changed:
            self.save()

    def _migrate_quote_payment_fields(self) -> None:
        from bot.quote_backfill import backfill_quote_fields

        changed = False
        for app in self.applications.values():
            if backfill_quote_fields(app, self):
                changed = True
        if changed:
            self.save()

    def _migrate_work_tasks(self) -> None:
        """Старый store.json без work_tasks — восстановить quote по активным заявкам."""
        if self.work_tasks:
            return
        for app in self.applications.values():
            if app.status == "awaiting_price":
                self._create_work_task(
                    "quote", "application", app.id, priority=10, preview="", save=False
                )

    def _migrate_orders_from_applications(self) -> None:
        """Заявки в работе без заказа → заказ awaiting_executor (после confirm opлаты)."""
        changed = False
        for app in self.applications.values():
            if app.status != "in_progress":
                continue
            if self.order_for_application(app.id):
                continue
            mid = self.application_claimed_by(app.id)
            self._create_order_from_application(app, manager_id=mid, save=False)
            changed = True
        if changed:
            self.save()

    def _migrate_orders_auto_matching(self) -> None:
        """Старые заказы awaiting_executor → автоподбор (MVP) → in_progress."""
        changed = False
        for order in list(self.orders.values()):
            if order.status != "awaiting_executor":
                continue
            self._start_order_matching(order.id, save=False)
            self._auto_match_executor_stub(order.id, save=False)
            changed = True
        if changed:
            self.save()

    def _migrate_order_managers(self) -> None:
        """Заказы без менеджера — из заявки и задач (после смены логики закрепления)."""
        changed = False
        now = utc_now_iso()
        for order in self.orders.values():
            if order.manager_telegram_id:
                continue
            mid = self.application_claimed_by(order.application_id)
            if not mid:
                mid = self.order_claimed_by(order.id)
            if not mid:
                continue
            order.manager_telegram_id = mid
            for t in self.work_tasks.values():
                if t.entity_type == "order" and t.entity_id == order.id:
                    t.status = "claimed"
                    t.claimed_by = mid
                    t.updated_at = now
            changed = True
        if changed:
            self.save()

    def _migrate_payment_verify_receipts(self) -> None:
        """Старые проверки без чека вернуть клиенту на обязательную загрузку."""
        changed = False
        now = utc_now_iso()
        for task in self.work_tasks.values():
            if task.task_type != "payment_verify" or task.status not in (
                "queued",
                "claimed",
            ):
                continue
            app = self.applications.get(task.entity_id)
            if app and app.payment_receipt:
                continue
            task.status = "cancelled"
            task.updated_at = now
            changed = True
        if changed:
            self.save()

    def save(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        payload = {
            "roles": {str(k): v for k, v in self.roles.items()},
            "applications": [asdict(a) for a in self.applications.values()],
            "orders": [asdict(o) for o in self.orders.values()],
            "work_tasks": [asdict(t) for t in self.work_tasks.values()],
            "manager_inbox": self.manager_inbox,
            "customer_inbox": {str(k): v for k, v in self.customer_inbox.items()},
            "customer_active_dialog": {
                str(k): v for k, v in self.customer_active_dialog.items()
            },
            "customer_chat_panel": {
                k: v for k, v in self.customer_chat_panel.items()
            },
            "customer_nav_orphan": {
                k: v for k, v in self.customer_nav_orphan.items()
            },
            "customer_chat_hint": {
                k: v for k, v in self.customer_chat_hint.items()
            },
            "customer_menu_anchor": {
                str(k): v for k, v in self.customer_menu_anchor.items()
            },
            "customer_finish_plaque_mid": {
                str(k): v for k, v in self.customer_finish_plaque_mid.items()
            },
            "customer_apps_list_mid": {
                str(k): v for k, v in self.customer_apps_list_mid.items()
            },
            "customer_apps_list_extra": {
                str(k): v for k, v in self.customer_apps_list_extra.items()
            },
            "customer_pick_app_mid": {
                str(k): v for k, v in self.customer_pick_app_mid.items()
            },
            "manager_requisites_templates": self.manager_requisites_templates,
            "manager_message_templates": self.manager_message_templates,
            "admin_global_macros": self.admin_global_macros,
            "admin_disputes": self.admin_disputes,
            "admin_owner_thread": self.admin_owner_thread,
            "admin_executor_meta": self.admin_executor_meta,
            "admin_executor_invites": self.admin_executor_invites,
            "admin_settings": self.admin_settings,
            "admin_announcements": self.admin_announcements,
            "admin_finance_notes": self.admin_finance_notes,
            "manager_workspace": self.manager_workspace,
            "executor_paused": self.executor_paused,
            "executor_offers": self.executor_offers,
            "executor_messages": self.executor_messages,
            "executor_payouts": self.executor_payouts,
            "work_submissions": self.work_submissions,
            "executor_submission_drafts": self.executor_submission_drafts,
        }
        tmp = DATA_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, DATA_FILE)
        try:
            from bot.crm_entities import sync_payload as sync_normalized
            from bot.crm_store import sync_payload

            sync_payload(payload)
            sync_normalized(payload)
        except Exception:
            pass

    def get_role(self, user_id: int) -> str | None:
        return self.roles.get(user_id)

    def set_role(self, user_id: int, role: str) -> None:
        self.roles[user_id] = role
        self.save()

    def set_customer_active_dialog(self, user_id: int, application_id: str) -> None:
        self.customer_active_dialog[user_id] = application_id
        self.save()

    def clear_customer_active_dialog(self, user_id: int) -> None:
        if user_id in self.customer_active_dialog:
            del self.customer_active_dialog[user_id]
            self.save()

    def get_customer_active_dialog(self, user_id: int) -> str | None:
        app_id = self.customer_active_dialog.get(user_id)
        if not app_id or app_id not in self.applications:
            return None
        return app_id

    @staticmethod
    def _chat_panel_key(user_id: int, application_id: str) -> str:
        return f"{user_id}:{application_id}"

    def set_customer_chat_panel(
        self, user_id: int, application_id: str, message_id: int
    ) -> None:
        self.customer_chat_panel[
            self._chat_panel_key(user_id, application_id)
        ] = message_id
        self.save()

    def get_customer_chat_panel(self, user_id: int, application_id: str) -> int | None:
        return self.customer_chat_panel.get(
            self._chat_panel_key(user_id, application_id)
        )

    def clear_customer_chat_panel(self, user_id: int, application_id: str) -> None:
        key = self._chat_panel_key(user_id, application_id)
        if key in self.customer_chat_panel:
            del self.customer_chat_panel[key]
            self.save()

    def pop_customer_chat_panel(
        self, user_id: int, application_id: str
    ) -> int | None:
        key = self._chat_panel_key(user_id, application_id)
        mid = self.customer_chat_panel.pop(key, None)
        if mid is not None:
            self.save()
        return mid

    def set_customer_nav_orphan(
        self, user_id: int, application_id: str, message_id: int
    ) -> None:
        self.customer_nav_orphan[
            self._chat_panel_key(user_id, application_id)
        ] = message_id
        self.save()

    def pop_customer_nav_orphan(
        self, user_id: int, application_id: str
    ) -> int | None:
        key = self._chat_panel_key(user_id, application_id)
        mid = self.customer_nav_orphan.pop(key, None)
        if mid is not None:
            self.save()
        return mid

    def set_customer_chat_hint(
        self, user_id: int, application_id: str, message_id: int
    ) -> None:
        self.customer_chat_hint[
            self._chat_panel_key(user_id, application_id)
        ] = message_id
        self.save()

    def get_customer_chat_hint(
        self, user_id: int, application_id: str
    ) -> int | None:
        return self.customer_chat_hint.get(
            self._chat_panel_key(user_id, application_id)
        )

    def pop_customer_chat_hint(
        self, user_id: int, application_id: str
    ) -> int | None:
        key = self._chat_panel_key(user_id, application_id)
        mid = self.customer_chat_hint.pop(key, None)
        if mid is not None:
            self.save()
        return mid

    def get_customer_menu_anchor(self, user_id: int) -> int | None:
        return self.customer_menu_anchor.get(user_id)

    def set_customer_menu_anchor(
        self,
        user_id: int,
        message_id: int,
        *,
        ephemeral: bool = False,
        dismiss_on_nav: bool = False,
    ) -> None:
        self.customer_menu_anchor[user_id] = message_id
        if ephemeral:
            self.customer_menu_ephemeral[user_id] = True
        elif user_id in self.customer_menu_ephemeral:
            del self.customer_menu_ephemeral[user_id]
        if dismiss_on_nav:
            self.customer_menu_dismiss_on_nav[user_id] = True
        elif user_id in self.customer_menu_dismiss_on_nav:
            del self.customer_menu_dismiss_on_nav[user_id]
        self.save()

    def customer_menu_anchor_ephemeral(self, user_id: int) -> bool:
        return bool(self.customer_menu_ephemeral.get(user_id))

    def customer_menu_dismiss_on_nav_pending(self, user_id: int) -> bool:
        return bool(self.customer_menu_dismiss_on_nav.get(user_id))

    def clear_customer_menu_dismiss_on_nav(self, user_id: int) -> None:
        if user_id in self.customer_menu_dismiss_on_nav:
            del self.customer_menu_dismiss_on_nav[user_id]
            self.save()

    def set_customer_finish_plaque(self, user_id: int, message_id: int) -> None:
        self.customer_finish_plaque_mid[user_id] = message_id
        self.save()

    def take_customer_finish_plaque(self, user_id: int) -> int | None:
        mid = self.customer_finish_plaque_mid.pop(user_id, None)
        if mid is not None:
            self.save()
        return mid

    def clear_customer_menu_anchor(self, user_id: int) -> None:
        if user_id in self.customer_menu_anchor:
            del self.customer_menu_anchor[user_id]
        if user_id in self.customer_menu_ephemeral:
            del self.customer_menu_ephemeral[user_id]
        if user_id in self.customer_menu_dismiss_on_nav:
            del self.customer_menu_dismiss_on_nav[user_id]
        if user_id in self.customer_finish_plaque_mid:
            del self.customer_finish_plaque_mid[user_id]
        self.save()

    def get_customer_menu_badge_shown(self, user_id: int) -> int:
        return self.customer_menu_badge_shown.get(user_id, -1)

    def set_customer_menu_badge_shown(self, user_id: int, count: int) -> None:
        self.customer_menu_badge_shown[user_id] = count

    def get_customer_apps_list_mid(self, user_id: int) -> int | None:
        return self.customer_apps_list_mid.get(user_id)

    def set_customer_apps_list_mid(self, user_id: int, message_id: int) -> None:
        old = self.customer_apps_list_mid.get(user_id)
        if old and old != message_id:
            extras = self.customer_apps_list_extra.setdefault(user_id, [])
            if old not in extras:
                extras.append(old)
        self.customer_apps_list_mid[user_id] = message_id

    def all_customer_apps_list_mids(self, user_id: int) -> list[int]:
        mids: list[int] = []
        main = self.customer_apps_list_mid.get(user_id)
        if main:
            mids.append(main)
        for mid in self.customer_apps_list_extra.get(user_id, []):
            if mid not in mids:
                mids.append(mid)
        return mids

    def clear_customer_apps_list_mid(self, user_id: int) -> None:
        self.customer_apps_list_mid.pop(user_id, None)
        self.customer_apps_list_extra.pop(user_id, None)
        self.save()

    def get_customer_pick_app_mid(self, user_id: int) -> int | None:
        return self.customer_pick_app_mid.get(user_id)

    def set_customer_pick_app_mid(self, user_id: int, message_id: int) -> None:
        self.customer_pick_app_mid[user_id] = message_id
        self.save()

    def clear_customer_pick_app_mid(self, user_id: int) -> None:
        if user_id in self.customer_pick_app_mid:
            self.customer_pick_app_mid.pop(user_id, None)
            self.save()

    def note_customer_apps_list_extra(
        self, user_id: int, message_id: int
    ) -> None:
        if not message_id:
            return
        main = self.customer_apps_list_mid.get(user_id)
        extras = self.customer_apps_list_extra.setdefault(user_id, [])
        if message_id != main and message_id not in extras:
            extras.append(message_id)

    def retain_customer_apps_list_mid(self, user_id: int, message_id: int) -> None:
        self.customer_apps_list_mid[user_id] = message_id
        self.customer_apps_list_extra.pop(user_id, None)

    def create_application(self, customer_telegram_id: int) -> ApplicationDraft:
        for aid in list(self.applications.keys()):
            old = self.applications.get(aid)
            if (
                old
                and old.customer_telegram_id == customer_telegram_id
                and old.status == "draft"
            ):
                del self.applications[aid]
        app = ApplicationDraft(id=str(uuid4()), customer_telegram_id=customer_telegram_id)
        self.applications[app.id] = app
        self.save()
        return app

    def customer_can_edit_application(
        self, app_id: str, user_id: int
    ) -> ApplicationDraft | None:
        app = self.applications.get(app_id)
        if not app or app.customer_telegram_id != user_id:
            return None
        if app.status != "awaiting_price":
            return None
        return app

    def touch_application_after_customer_edit(
        self, app_id: str, *, note: str
    ) -> ApplicationDraft | None:
        app = self.applications.get(app_id)
        if not app:
            return None
        preview = f"{app.work_type_name}: {app.topic[:80]}"
        self.manager_inbox.append(
            {
                "type": "application_edit",
                "application_id": app_id,
                "text": note[:500],
                "at": utc_now_iso(),
            }
        )
        for task in self.work_tasks.values():
            if (
                task.entity_type == "application"
                and task.entity_id == app_id
                and task.status in ("queued", "claimed")
            ):
                task.preview = f"Клиент изменил заявку — {preview}"[:500]
                task.updated_at = utc_now_iso()
        self.save()
        return app

    def submit_application(self, app_id: str) -> ApplicationDraft | None:
        app = self.applications.get(app_id)
        if not app:
            return None
        from bot.application_details import validate_application_details
        if app.status != "draft" or validate_application_details(app):
            return None
        if app.detailed_form and sum(1 for other in self.applications.values() if other.id != app.id and other.customer_telegram_id == app.customer_telegram_id and other.status in ("awaiting_price", "awaiting_payment", "payment_verification")) >= 5:
            return None
        app.status = "awaiting_price"
        self._create_work_task(
            "quote",
            "application",
            app_id,
            priority=10,
            preview=f"Новая заявка: {app.work_type_name}",
        )
        self.save()
        return app

    def _create_work_task(
        self,
        task_type: str,
        entity_type: str,
        entity_id: str,
        *,
        priority: int = 0,
        preview: str = "",
        save: bool = True,
    ) -> WorkTask:
        task = WorkTask(
            id=str(uuid4()),
            task_type=task_type,
            entity_type=entity_type,
            entity_id=entity_id,
            priority=priority,
            preview=preview[:500],
        )
        self.work_tasks[task.id] = task
        if save:
            self.save()
        return task

    def open_tasks_for_entity(self, entity_id: str) -> list[WorkTask]:
        return [
            t
            for t in self.work_tasks.values()
            if t.entity_id == entity_id and t.status in ("queued", "claimed")
        ]

    def upsert_customer_message_task(self, application_id: str, preview: str) -> WorkTask:
        now = utc_now_iso()
        for t in self.open_tasks_for_entity(application_id):
            if t.task_type == "customer_message":
                t.preview = preview[:500]
                t.updated_at = now
                if t.status == "claimed":
                    t.status = "queued"
                    t.claimed_by = None
                self.save()
                return t
        return self._create_work_task(
            "customer_message",
            "application",
            application_id,
            priority=5,
            preview=preview[:500],
        )

    def claim_work_task(
        self, task_id: str, manager_telegram_id: int
    ) -> tuple[WorkTask | None, str | None]:
        """Возврат (task, error_code). error_code='TASK_ALREADY_CLAIMED' если занято."""
        task = self.work_tasks.get(task_id)
        if not task or task.status not in ("queued", "claimed"):
            return None, "NOT_FOUND"
        if task.claimed_by and task.claimed_by != manager_telegram_id:
            return None, "TASK_ALREADY_CLAIMED"
        task.status = "claimed"
        task.claimed_by = manager_telegram_id
        task.updated_at = utc_now_iso()
        self.save()
        return task, None

    def claim_open_tasks(self, application_id: str, manager_telegram_id: int) -> None:
        """Устарело: используйте claim_application (явная кнопка «Взять в работу»)."""
        self.claim_application(application_id, manager_telegram_id)

    def application_claimed_by(self, application_id: str) -> int | None:
        """Менеджер заявки: открытые задачи; иначе последний claimed_by в work_tasks."""
        app = self.applications.get(application_id)
        if app and app.manager_panel.get("owner_id"):
            return app.manager_panel["owner_id"]
        open_tasks = self.open_tasks_for_entity(application_id)
        owners = {t.claimed_by for t in open_tasks if t.claimed_by}
        if owners:
            if len(owners) == 1:
                return owners.pop()
            return sorted(owners)[0]
        candidates: list[tuple[str, int]] = []
        for t in self.work_tasks.values():
            if t.entity_id != application_id or not t.claimed_by:
                continue
            candidates.append((t.updated_at or t.created_at, t.claimed_by))
        if not candidates:
            return None
        candidates.sort(key=lambda x: x[0], reverse=True)
        return candidates[0][1]

    def claim_application(
        self, application_id: str, manager_telegram_id: int
    ) -> tuple[bool, str | None]:
        """Все открытые work_tasks по заявке — одному менеджеру."""
        tasks = self.open_tasks_for_entity(application_id)
        if not tasks:
            return False, "NOT_FOUND"
        owner = self.application_claimed_by(application_id)
        if owner is not None and owner != manager_telegram_id:
            return False, "TASK_ALREADY_CLAIMED"
        for t in tasks:
            if t.claimed_by and t.claimed_by != manager_telegram_id:
                return False, "TASK_ALREADY_CLAIMED"
        now = utc_now_iso()
        for t in tasks:
            t.status = "claimed"
            t.claimed_by = manager_telegram_id
            t.updated_at = now
        self.save()
        return True, None

    def manager_may_act_on_application(
        self, application_id: str, manager_id: int
    ) -> tuple[bool, str]:
        owner = self.application_claimed_by(application_id)
        if owner is None:
            return False, "Сначала «✋ Взять в работу» в карточке заявки."
        if owner != manager_id:
            return False, f"Заявка закреплена за менеджером tg:{owner}."
        return True, ""

    def complete_tasks(
        self,
        entity_id: str,
        *,
        task_types: set[str] | None = None,
        save: bool = True,
    ) -> int:
        now = utc_now_iso()
        n = 0
        for t in self.work_tasks.values():
            if t.entity_id != entity_id or t.status not in ("queued", "claimed"):
                continue
            if task_types is not None and t.task_type not in task_types:
                continue
            t.status = "completed"
            t.updated_at = now
            n += 1
        if n and save:
            self.save()
        return n

    def cancel_tasks_for_entity(self, entity_id: str) -> None:
        now = utc_now_iso()
        changed = False
        for t in self.work_tasks.values():
            if t.entity_id != entity_id or t.status not in ("queued", "claimed"):
                continue
            t.status = "cancelled"
            t.updated_at = now
            changed = True
        if changed:
            self.save()

    def find_task(self, task_id: str) -> WorkTask | None:
        return self.work_tasks.get(task_id)

    def find_task_by_id_prefix(self, prefix: str) -> WorkTask | None:
        for t in self.work_tasks.values():
            if t.id.startswith(prefix):
                return t
        return None

    _TERMINAL_APP_STATUSES = frozenset({"closed", "cancelled"})
    _MANAGER_MAY_REFUSE_STATUSES = frozenset({"awaiting_price", "awaiting_payment"})
    _MANAGER_MAY_COMPLETE_STATUSES = frozenset({"in_progress"})
    _TERMINAL_ORDER_STATUSES = frozenset({"closed", "cancelled"})
    _ORDER_MAY_REFUSE_STATUSES = frozenset({"awaiting_executor"})
    _ORDER_MAY_CLOSE_STATUSES = frozenset({"delivered"})

    def has_open_payment_verify(self, application_id: str) -> bool:
        return any(
            t.task_type == "payment_verify"
            for t in self.open_tasks_for_entity(application_id)
        )

    def upsert_payment_verify_task(self, application_id: str) -> WorkTask:
        now = utc_now_iso()
        owner = self.application_claimed_by(application_id)
        for t in self.open_tasks_for_entity(application_id):
            if t.task_type == "payment_verify":
                t.preview = "Клиент приложил чек — проверить оплату"
                t.updated_at = now
                if owner is not None:
                    t.status = "claimed"
                    t.claimed_by = owner
                self.save()
                return t
        task = self._create_work_task(
            "payment_verify",
            "application",
            application_id,
            priority=8,
            preview="Клиент приложил чек — проверить оплату",
            save=False,
        )
        if owner is not None:
            task.status = "claimed"
            task.claimed_by = owner
        self.save()
        return task

    def report_payment(
        self, app_id: str, *, receipt: dict[str, Any]
    ) -> ApplicationDraft | None:
        app = self.applications.get(app_id)
        if not app or app.status != "awaiting_payment":
            return None
        if self.has_open_payment_verify(app_id):
            return None
        if not receipt.get("file_id") or receipt.get("kind") not in ("file", "photo"):
            return None
        app.payment_receipt = dict(receipt)
        app.payment_receipt_version = uuid4().hex[:8]
        if app.payment_stages:
            app.payment_stages[app.current_stage]["receipt"] = dict(receipt)
            app.payment_stages[app.current_stage]["customer_notice_pending"] = False
        app.payment_reject_note = None
        self.upsert_payment_verify_task(app_id)
        self.save()
        from bot.panel_feed import touch_manager_panel_feed

        touch_manager_panel_feed()
        return app

    def confirm_payment(
        self, app_id: str
    ) -> tuple[ApplicationDraft | None, str | None]:
        """§6.6: payment_verify → completed, заявка в работе."""
        app = self.applications.get(app_id)
        if not app:
            return None, "NOT_FOUND"
        if app.status != "awaiting_payment":
            return None, "BAD_STATUS"
        if not self.has_open_payment_verify(app_id):
            return None, "NO_TASK"
        if not app.payment_receipt:
            return None, "NO_RECEIPT"
        if app.payment_stages:
            stage = app.payment_stages[app.current_stage]
            if stage.get("status") != "awaiting_payment":
                return None, "BAD_STATUS"
            order = self.order_for_application(app_id)
            if app.current_stage and (not order or order.status != "awaiting_stage_payment" or (not order.executor_telegram_id and not app.manager_panel.get("settlement_per_stage"))):
                return None, "BAD_STATUS"
            stage.update(status="in_progress", paid_at=utc_now_iso())
            if order:
                order.status = "in_progress"
                stage["executor_id"] = stage.get("executor_id") or order.executor_telegram_id
                if stage.get("executor_deadline"):
                    order.deadline_at = stage["executor_deadline"]
                stage["executor_notice_pending"] = True
                if app.manager_panel.get("settlement_per_stage"):
                    if stage.get("revision_state") in {"pending", "search"}:
                        order.status = "reassignment_pending"
                        stage["executor_notice_pending"] = False
                    else:
                        from bot.manager_stage_specs import activate_stage_executor
                        activate_stage_executor(self, app, order, stage)
        self.complete_tasks(app_id, task_types={"payment_verify"}, save=False)
        app.status = "in_progress"
        manager_id = self.application_claimed_by(app_id)
        self._create_order_from_application(app, manager_id=manager_id, save=False)
        self.save()
        from bot.panel_feed import touch_manager_panel_feed

        touch_manager_panel_feed()
        return app, None

    def reject_payment(
        self,
        app_id: str,
        *,
        manager_id: int | None = None,
        note: str = "",
    ) -> tuple[ApplicationDraft | None, str | None]:
        """§6.6: отклонить оплату, заявка остаётся awaiting_payment."""
        app = self.applications.get(app_id)
        if not app:
            return None, "NOT_FOUND"
        if app.status != "awaiting_payment":
            return None, "BAD_STATUS"
        if not self.has_open_payment_verify(app_id):
            return None, "NO_TASK"
        self.complete_tasks(app_id, task_types={"payment_verify"})
        app.payment_receipt = None
        body = note.strip() or (
            "Оплата не подтверждена. Проверьте реквизиты или напишите менеджеру."
        )
        app.payment_reject_note = body[:500]
        reject_at = utc_now_iso()
        app.payment_reject_history = list(app.payment_reject_history or [])
        app.payment_reject_history.append(
            {
                "at": reject_at,
                "note": body[:500],
                "customer_text": body[:500],
                "manager_telegram_id": manager_id,
            }
        )
        store_line = f"Менеджер: оплата не подтверждена.\nКлиенту: {body}"
        self.log_manager_out(
            app_id,
            store_line,
            customer_telegram_id=app.customer_telegram_id,
            manager_telegram_id=manager_id,
            kind="payment_reject",
        )
        self.push_customer_message(
            app.customer_telegram_id,
            body,
            kind="message",
            application_id=app_id,
        )
        self.save()
        return app, None

    def terminalize_application(
        self, app_id: str, *, status: str
    ) -> tuple[ApplicationDraft | None, str | None]:
        if status not in self._TERMINAL_APP_STATUSES:
            return None, "Недопустимый терминальный статус"
        app = self.applications.get(app_id)
        if not app:
            return None, "Заявка не найдена"
        if app.status in self._TERMINAL_APP_STATUSES:
            return None, "Заявка уже завершена"
        if app.payment_stages and self.active_order_for_application(app_id):
            return None, "У заявки есть действующий заказ. Управляйте им в карточке заказа."
        if status == "closed" and app.status not in self._MANAGER_MAY_COMPLETE_STATUSES:
            return (
                None,
                "Завершить можно только заявку в работе (после подтверждения оплаты).",
            )
        if status == "closed" and self.active_order_for_application(app_id):
            return (
                None,
                "Оплата подтверждена — ведите заказ во вкладке «Заказы».",
            )
        if status == "cancelled" and app.status not in self._MANAGER_MAY_REFUSE_STATUSES:
            return (
                None,
                "Отказ доступен только до начала работы (ждёт цену или оплату).",
            )
        app.status = status
        self.cancel_tasks_for_entity(app_id)
        self.save()
        return app, None

    def close_application(self, app_id: str, *, status: str = "closed") -> ApplicationDraft | None:
        app, _err = self.terminalize_application(app_id, status=status)
        return app

    def find_order_by_id_prefix(self, prefix: str) -> OrderDraft | None:
        if not prefix:
            return None
        if prefix in self.orders:
            return self.orders[prefix]
        for o in self.orders.values():
            if o.id.startswith(prefix):
                return o
        return None

    def order_for_application(self, application_id: str) -> OrderDraft | None:
        for o in self.orders.values():
            if o.application_id == application_id:
                return o
        return None

    def active_order_for_application(self, application_id: str) -> OrderDraft | None:
        o = self.order_for_application(application_id)
        if o and o.status not in self._TERMINAL_ORDER_STATUSES:
            return o
        return None

    def _create_order_from_application(
        self,
        app: ApplicationDraft,
        *,
        manager_id: int | None = None,
        save: bool = True,
    ) -> OrderDraft:
        existing = self.order_for_application(app.id)
        if existing:
            if manager_id and not existing.manager_telegram_id:
                existing.manager_telegram_id = manager_id
                self._claim_order_tasks(existing.id, manager_id, save=False)
                if save:
                    self.save()
            return existing
        if manager_id is None:
            manager_id = self.application_claimed_by(app.id)
        from bot.executor_compensation import compensation_kopecks
        order = OrderDraft(
            id=str(uuid4()),
            application_id=app.id,
            customer_telegram_id=app.customer_telegram_id,
            executor_payout_kopecks=app.manager_panel.get("executor_fee_kopecks", compensation_kopecks(app.price_rub)),
            work_type_code=app.work_type_code,
            work_type_name=app.work_type_name,
            topic=app.topic,
            description=app.description,
            parts_count=app.parts_count,
            status="awaiting_executor",
            manager_telegram_id=manager_id,
            created_at=utc_now_iso(),
        )
        order.deadline_at = self._default_order_deadline(app)
        if app.manager_panel.get("executor_deadline"):
            order.deadline_at = app.manager_panel["executor_deadline"]
        if app.payment_stages and app.payment_stages[app.current_stage].get("executor_deadline"):
            order.deadline_at = app.payment_stages[app.current_stage]["executor_deadline"]
        self.orders[order.id] = order
        task = self._create_work_task(
            "assignment_sla",
            "order",
            order.id,
            priority=15,
            preview=f"Заказ закреплён: {order.work_type_name}",
            save=False,
        )
        if manager_id:
            task.status = "claimed"
            task.claimed_by = manager_id
            task.updated_at = utc_now_iso()
        self._start_order_matching(order.id, save=False)
        from bot.config import settings

        if settings.executor_ids():
            from bot.executor_offers import create_offers_for_order

            create_offers_for_order(self, order.id, save=save)
        elif not app.payment_stages and not app.manager_panel:
            order = self._auto_match_executor_stub(order.id, save=False) or order
        if save:
            self.save()
        return order

    def add_executor_message(self, order_id: str, sender: str, sender_id: int,
                             text: str = "", attachment: dict | None = None,
                             reply_to_msg_id: str | None = None) -> dict:
        row = {"id": uuid4().hex, "order_id": order_id, "sender": sender,
               "sender_id": sender_id, "text": text, "attachment": attachment,
               "at": utc_now_iso(), "manager_read": sender == "manager"}
        order = self.orders.get(order_id)
        row["assignment_version"] = order.assignment_version if order else 0
        if sender == "executor":
            from bot.config import settings
            order = self.orders.get(order_id)
            recipients = {order.manager_telegram_id} if order and order.manager_telegram_id else settings.manager_ids()
            row["manager_notification_pending"] = list(recipients)
        if sender == "manager":
            row["executor_read"] = False
            row["executor_notified"] = False
        if reply_to_msg_id:
            row["reply_to_msg_id"] = reply_to_msg_id
        self.executor_messages.append(row)
        self.save()
        if sender in {"executor", "system"}:
            from bot.panel_feed import touch_manager_panel_feed

            touch_manager_panel_feed()
        return row

    def executor_conversation(self, order_id: str) -> list[dict]:
        return [r for r in self.executor_messages if r.get("order_id") == order_id]

    def executor_conversation_for(self, order_id: str, executor_id: int) -> list[dict]:
        order = self.orders.get(order_id)
        if not order or order.executor_telegram_id != executor_id:
            return []
        return [r for r in self.executor_conversation(order_id) if r.get("assignment_version", 0) == order.assignment_version]

    def executor_unread_messages(self, executor_id: int, order_id: str | None = None) -> list[dict]:
        return [r for r in self.executor_messages if (r.get("sender") == "manager" or (r.get("sender") == "system" and r.get("executor_attention"))) and not r.get("executor_read")
                and (order := self.orders.get(r.get("order_id", ""))) is not None
                and order.executor_telegram_id == executor_id
                and r.get("assignment_version", 0) == order.assignment_version
                and order.status not in self._TERMINAL_ORDER_STATUSES
                and (order_id is None or order.id == order_id)]

    def mark_executor_messages_read(self, executor_id: int, order_id: str, message_ids: set[str] | None = None) -> None:
        rows = self.executor_unread_messages(executor_id, order_id)
        if message_ids is not None:
            rows = [r for r in rows if r.get("id") in message_ids]
        for row in rows:
            row["executor_read"] = True
        if rows:
            self.save()

    def executor_unseen_offers(self, executor_id: int) -> list[dict]:
        return [row for row in self.pending_offers_for_executor(executor_id) if not row.get("seen_at")]

    def mark_executor_offers_seen(self, executor_id: int, offer_ids: set[str]) -> None:
        allowed = {r["id"] for r in self.pending_offers_for_executor(executor_id)} & offer_ids
        for row in self.executor_offers:
            if row.get("id") in allowed:
                row["seen_at"] = utc_now_iso()
        if allowed:
            self.save()

    def submissions_for_order(self, order_id: str) -> list[dict]:
        return [r for r in self.work_submissions if r.get("order_id") == order_id]

    def _normalize_executor_submission_files(self, order_id: str, files: list[dict]) -> tuple[list[dict] | None, str | None]:
        prior = self.submissions_for_order(order_id)
        previous = prior[-1] if prior else None
        normalized: list[dict] = []
        for entry in files:
            reuse_index = entry.get("reuseFromIndex")
            if reuse_index is None:
                if not entry.get("file_id"):
                    return None, "Добавьте от 1 до 10 файлов"
                normalized.append(entry)
                continue
            if not previous or not isinstance(reuse_index, int):
                return None, "Повторное использование файла недоступно"
            review = (previous.get("file_reviews") or {}).get(str(reuse_index), {})
            if review.get("state") != "approved":
                return None, "Можно повторно использовать только одобренные файлы"
            source_files = previous.get("files") or []
            if reuse_index < 0 or reuse_index >= len(source_files) or not source_files[reuse_index].get("file_id"):
                return None, "Исходный файл недоступен"
            copied = dict(source_files[reuse_index])
            copied["reused_from_version"] = previous.get("version")
            copied["reuseFromIndex"] = reuse_index
            normalized.append(copied)
        if not normalized or len(normalized) > 10:
            return None, "Добавьте от 1 до 10 файлов"
        return normalized, None

    def submit_executor_work(self, order_id: str, executor_id: int, files: list[dict], comment: str) -> tuple[dict | None, str | None]:
        order = self.orders.get(order_id)
        if not order or order.executor_telegram_id != executor_id:
            return None, "Заказ недоступен"
        if order.status != "in_progress":
            return None, "Работу можно отправить только по заказу в работе"
        files, normalize_error = self._normalize_executor_submission_files(order_id, files)
        if normalize_error:
            return None, normalize_error
        row = {"id": uuid4().hex, "order_id": order_id, "executor_id": executor_id,
               "version": len(self.submissions_for_order(order_id)) + 1,
               "files": files, "comment": comment[:4000], "submitted_at": utc_now_iso(),
               "status": "review", "review_comment": "", "manager_notice_pending": True}
        app = self.applications.get(order.application_id)
        if app and app.payment_stages:
            row["stage"] = app.current_stage
        self.work_submissions.append(row)
        updated, err = self.advance_order(order_id, action="submit_review")
        if not updated:
            self.work_submissions.remove(row)
            return None, err
        self.add_executor_message(order_id, sender="system", sender_id=executor_id, text=f"Исполнитель сдал работу на проверку · версия {row['version']}", attachment=None)
        from bot.panel_feed import touch_manager_panel_feed

        touch_manager_panel_feed()
        return row, None

    def review_executor_work(self, order_id: str, manager_id: int, decision: str, comment: str) -> tuple[dict | None, str | None]:
        order = self.orders.get(order_id)
        allowed, tip = self.manager_may_act_on_order(order_id, manager_id)
        if not order or not allowed:
            return None, tip or "Заказ не найден"
        rows = self.submissions_for_order(order_id)
        row = rows[-1] if rows else None
        if order.status != "quality_review" or not row or row.get("status") != "review":
            return None, "Нет работы, ожидающей проверки"
        if decision not in ("accept", "revise"):
            return None, "Неизвестное решение"
        if decision == "revise" and not comment.strip():
            return None, "Укажите, что нужно исправить"
        row.update(status="accepted" if decision == "accept" else "revision",
                   review_comment=comment.strip()[:4000], reviewed_at=utc_now_iso(), manager_id=manager_id, executor_review_notice_pending=True)
        if decision == "accept":
            order.status = "quality_accepted"
            self.complete_tasks(order_id, task_types={"quality"})
            self.save()
        else:
            order.status = "in_progress"
            self.complete_tasks(order_id, task_types={"quality"})
            self.save()
        event = self.add_executor_message(order_id, sender="system", sender_id=manager_id, text=(f"Работа принята · версия {row['version']}" if decision == "accept" else f"Работа возвращена на доработку · версия {row['version']}: {row['review_comment']}"), attachment=None)
        event.update(executor_attention=True, executor_read=False, executor_notified=True)
        self.save()
        return row, None

    def executor_has_capacity(self, executor_id: int) -> bool:
        limit = int((self.admin_executor_meta.get(str(executor_id)) or {}).get("work_limit") or 0)
        return limit <= 0 or len(self.executor_orders(executor_id)) < limit

    def pending_offers_for_executor(self, executor_id: int) -> list[dict]:
        from bot.config import settings
        if self.get_role(executor_id) != "executor" or executor_id not in settings.executor_ids():
            return []
        if executor_id in self.executor_paused or not self.executor_has_capacity(executor_id):
            return []
        out: list[dict] = []
        for o in self.executor_offers:
            if o.get("status") != "pending":
                continue
            if int(o.get("executor_telegram_id") or 0) != int(executor_id):
                continue
            order = self.orders.get(o.get("order_id", ""))
            if not order or order.status != "awaiting_executor" or (not settings.allow_self_assignment and int(executor_id) in {order.customer_telegram_id, order.manager_telegram_id}):
                continue
            out.append(dict(o))
        out.sort(key=lambda x: x.get("created_at") or "")
        return out

    def executor_orders(self, executor_id: int) -> list[OrderDraft]:
        eid = int(executor_id)
        rows = [
            o
            for o in self.orders.values()
            if o.executor_telegram_id == eid
            and o.status not in self._TERMINAL_ORDER_STATUSES
            and o.status != "refund_pending"
        ]
        rows.sort(key=lambda x: x.created_at or "")
        return rows

    def accept_executor_offer(
        self, offer_id: str, *, executor_id: int
    ) -> tuple[OrderDraft | None, str | None]:
        offer = None
        for o in self.executor_offers:
            if o.get("id") == offer_id or str(o.get("id", "")).startswith(offer_id):
                offer = o
                break
        if not offer or offer.get("status") != "pending":
            return None, "Оффер не найден или уже обработан"
        if int(offer.get("executor_telegram_id") or 0) != int(executor_id):
            return None, "Это предложение не для вас"
        order = self.orders.get(offer.get("order_id", ""))
        if not order or order.status != "awaiting_executor":
            return None, "Заказ уже не ждёт исполнителя"
        from bot.config import settings
        if self.get_role(executor_id) != "executor" or executor_id not in settings.executor_ids():
            return None, "Рабочий доступ исполнителя недоступен"
        if int(executor_id) in self.executor_paused or int(executor_id) in order.previous_executor_ids or not self.executor_has_capacity(executor_id):
            return None, "Предложение недоступно"
        if not settings.allow_self_assignment and int(executor_id) in {order.customer_telegram_id, order.manager_telegram_id}:
            return None, "Нельзя принять собственный заказ"
        if order.executor_payout_kopecks is None:
            from bot.executor_compensation import compensation_kopecks
            app = self.applications.get(order.application_id)
            order.executor_payout_kopecks = compensation_kopecks(app.price_rub if app else None)
        now = utc_now_iso()
        offer["status"] = "accepted"
        offer["responded_at"] = now
        for o in self.executor_offers:
            if o.get("order_id") == order.id and o.get("id") != offer.get("id"):
                if o.get("status") == "pending":
                    o["status"] = "expired"
                    o["responded_at"] = now
        order.executor_telegram_id = int(executor_id)
        app = self.applications.get(order.application_id)
        if app and app.payment_stages:
            app.payment_stages[app.current_stage]["executor_id"] = int(executor_id)
        order.status = "in_progress"
        order.executor_accepted_at = now
        order.executor_acceptance_seen = False
        self.add_executor_message(order.id, sender="system", sender_id=executor_id, text="Исполнитель принял заказ. Работа началась.", attachment=None)
        self.complete_tasks(order.id, task_types={"matching", "assignment_sla"})
        self.save()
        return order, None

    def reject_executor_offer(
        self, offer_id: str, *, executor_id: int
    ) -> tuple[dict | None, str | None]:
        offer = None
        for o in self.executor_offers:
            if o.get("id") == offer_id or str(o.get("id", "")).startswith(offer_id):
                offer = o
                break
        if not offer or offer.get("status") != "pending":
            return None, "Оффер не найден или уже обработан"
        if int(offer.get("executor_telegram_id") or 0) != int(executor_id):
            return None, "Это предложение не для вас"
        offer["status"] = "rejected"
        offer["responded_at"] = utc_now_iso()
        self.save()
        return offer, None

    def request_reassignment(self, order_id: str, executor_id: int, reason: str) -> tuple[OrderDraft | None, str | None]:
        order = self.orders.get(order_id)
        if not order or order.executor_telegram_id != executor_id or order.status != "in_progress":
            return None, "Обращение недоступно для этого заказа"
        if len(reason.strip()) < 5:
            return None, "Опишите причину подробнее"
        order.status = "reassignment_pending"
        order.resume_notice_pending = False
        order.reassignment_reason = reason.strip()[:2000]
        order.reassignment_requested_at = utc_now_iso()
        order.reassignment_notice_pending = bool(order.manager_telegram_id)
        self.save()
        return order, None

    def resume_executor(self, order_id: str, manager_id: int) -> tuple[OrderDraft | None, str | None]:
        order = self.orders.get(order_id)
        allowed, tip = self.manager_may_act_on_order(order_id, manager_id)
        if not order or not allowed or order.status != "reassignment_pending":
            return None, tip or "Возобновление недоступно"
        order.status = "in_progress"
        order.reassignment_notice_pending = False
        order.resume_notice_pending = bool(order.executor_telegram_id)
        self.save()
        return order, None

    def reassign_executor(self, order_id: str, manager_id: int) -> tuple[OrderDraft | None, str | None]:
        order = self.orders.get(order_id)
        allowed, tip = self.manager_may_act_on_order(order_id, manager_id)
        if not order or not allowed or order.status != "reassignment_pending":
            return None, tip or "Переназначение недоступно"
        if any(d.get("status") == "open" for d in order.disputes):
            return None, "Сначала рассмотрите спор по заказу"
        previous = order.executor_telegram_id
        if previous:
            order.reassignment_updates.append({"recipient": previous, "kind": "former_executor", "pending": True})
        order.reassignment_updates.append({"recipient": order.customer_telegram_id, "kind": "customer", "pending": True})
        if previous and previous not in order.previous_executor_ids:
            order.previous_executor_ids.append(previous)
        order.executor_telegram_id = None
        order.reassignment_notice_pending = False
        order.resume_notice_pending = False
        order.assignment_version += 1
        order.executor_accepted_at = None
        order.executor_acceptance_seen = True
        order.executor_notice_message_id = None
        order.status = "awaiting_executor"
        self.executor_submission_drafts.pop(order.id, None)
        self._start_order_matching(order.id, save=False)
        from bot.executor_offers import create_offers_for_order
        create_offers_for_order(self, order.id)
        self.save()
        return order, None

    def _start_order_matching(self, order_id: str, *, save: bool = True) -> None:
        """matching/start после создания заказа (§5 — подбор исполнителя)."""
        order = self.orders.get(order_id)
        if not order or order.status in self._TERMINAL_ORDER_STATUSES:
            return
        now = utc_now_iso()
        has = False
        for t in self.open_tasks_for_entity(order_id):
            if t.entity_type == "order" and t.task_type == "matching":
                t.preview = "Автоподбор исполнителя"
                t.updated_at = now
                has = True
        if not has:
            t = self._create_work_task(
                "matching",
                "order",
                order_id,
                priority=12,
                preview="Автоподбор исполнителя",
                save=False,
            )
            if order.manager_telegram_id:
                t.status = "claimed"
                t.claimed_by = order.manager_telegram_id
                t.updated_at = now
        if save:
            self.save()

    def _auto_match_executor_stub(self, order_id: str, *, save: bool = True) -> OrderDraft | None:
        """
        MVP: сразу после matching/start — in_progress (аналог executor_accepted).
        В проде здесь будет очередь офферов исполнителям.
        """
        order = self.orders.get(order_id)
        if not order or order.status != "awaiting_executor":
            return order
        order.status = "in_progress"
        self.complete_tasks(
            order_id, task_types={"matching", "assignment_sla"}
        )
        if save:
            self.save()
        return order

    def _claim_order_tasks(
        self, order_id: str, manager_telegram_id: int, *, save: bool = True
    ) -> None:
        now = utc_now_iso()
        for t in self.work_tasks.values():
            if t.entity_type != "order" or t.entity_id != order_id:
                continue
            if t.status not in ("queued", "claimed"):
                continue
            t.status = "claimed"
            t.claimed_by = manager_telegram_id
            t.updated_at = now
        if save:
            self.save()

    def order_claimed_by(self, order_id: str) -> int | None:
        order = self.orders.get(order_id)
        if order and order.manager_telegram_id:
            return order.manager_telegram_id
        open_tasks = [
            t
            for t in self.open_tasks_for_entity(order_id)
            if t.entity_type == "order"
        ]
        owners = {t.claimed_by for t in open_tasks if t.claimed_by}
        if owners:
            if len(owners) == 1:
                return owners.pop()
            return sorted(owners)[0]
        candidates: list[tuple[str, int]] = []
        for t in self.work_tasks.values():
            if t.entity_type != "order" or t.entity_id != order_id or not t.claimed_by:
                continue
            candidates.append((t.updated_at or t.created_at, t.claimed_by))
        if not candidates:
            return None
        candidates.sort(key=lambda x: x[0], reverse=True)
        return candidates[0][1]

    def claim_order(
        self, order_id: str, manager_telegram_id: int
    ) -> tuple[bool, str | None]:
        """Заказы не берутся из общего пула — только закрепление из заявки."""
        _ = manager_telegram_id
        order = self.orders.get(order_id)
        if not order or order.status in self._TERMINAL_ORDER_STATUSES:
            return False, "NOT_FOUND"
        return False, "ORDER_AUTO_ASSIGNED"

    def manager_may_act_on_order(
        self, order_id: str, manager_id: int
    ) -> tuple[bool, str]:
        owner = self.order_claimed_by(order_id)
        if owner is None:
            return (
                False,
                "У заказа не назначен менеджер (сначала ведите заявку до оплаты).",
            )
        if owner != manager_id:
            return False, f"Заказ ведёт менеджер tg:{owner}."
        return True, ""

    def advance_order(
        self, order_id: str, *, action: str
    ) -> tuple[OrderDraft | None, str | None]:
        order = self.orders.get(order_id)
        if not order or order.status in self._TERMINAL_ORDER_STATUSES:
            return None, "Заказ не найден"
        if action in ("accept_quality", "deliver_accepted") and any(d.get("status") == "open" for d in order.disputes):
            return None, "По заказу открыт спор: выдача приостановлена."
        if action == "start_work":
            return (
                None,
                "Подбор исполнителя и старт работы выполняются автоматически после оплаты.",
            )
        transitions = {
            "submit_review": ("in_progress", "quality_review"),
            "accept_quality": ("quality_review", "delivered"),
            "deliver_accepted": ("quality_accepted", "delivered"),
        }
        pair = transitions.get(action)
        if not pair:
            return None, "Неизвестное действие"
        need, target = pair
        if order.status != need:
            return None, f"Нельзя сейчас: статус «{order.status}»"
        if target == "delivered":
            submissions = self.submissions_for_order(order_id)
            latest = submissions[-1] if submissions else None
            delivered = set((latest or {}).get("customer_delivered_indices") or [])
            files = (latest or {}).get("files") or []
            if not latest or latest.get("status") != "accepted" or not any(isinstance(i, int) and 0 <= i < len(files) for i in delivered):
                return None, "Сначала примите последнюю версию работы и передайте хотя бы один её файл заказчику в разделе «Работа исполнителя»."
        order.status = target
        if target == "delivered":
            order.review_delivery_token = uuid4().hex[:8]
            order.review_opened_token = None
            order.review_opened_indices = []
            order.review_deadline_at = None
            order.review_requested_at = None
            order.review_notice_pending = True
        if action == "submit_review":
            qtask = self._create_work_task(
                "quality",
                "order",
                order_id,
                priority=20,
                preview="Работа на проверке качества",
                save=False,
            )
            if order.manager_telegram_id:
                qtask.status = "claimed"
                qtask.claimed_by = order.manager_telegram_id
                qtask.updated_at = utc_now_iso()
        elif action == "accept_quality":
            self.complete_tasks(order_id, task_types={"quality"})
        self.save()
        return order, None

    def terminalize_order(
        self, order_id: str, *, status: str
    ) -> tuple[OrderDraft | None, str | None]:
        if status not in self._TERMINAL_ORDER_STATUSES:
            return None, "Недопустимый терминальный статус"
        order = self.orders.get(order_id)
        if not order:
            return None, "Заказ не найден"
        app = self.applications.get(order.application_id)
        if status == "closed" and app and app.payment_stages and any(stage.get("status") != "accepted" for stage in app.payment_stages):
            return None, "Сначала заказчик должен принять все оплаченные части заказа."
        if order.status in self._TERMINAL_ORDER_STATUSES:
            return None, "Заказ уже завершён"
        if status == "closed" and order.status not in self._ORDER_MAY_CLOSE_STATUSES:
            return None, "Закрыть можно только выданный заказ."
        if status == "closed" and any(d.get("status") == "open" for d in order.disputes):
            return None, "По заказу открыт спор: завершение и выплата приостановлены."
        if status == "closed":
            deadline = order.review_deadline_at
            try:
                expired = bool(deadline and datetime.fromisoformat(deadline) <= datetime.now(timezone.utc))
            except (ValueError, TypeError):
                expired = False
            if not order.customer_accepted_at and not expired:
                return None, "Ожидается приёмка заказчика или окончание срока правок."
        if status == "cancelled" and order.status not in self._ORDER_MAY_REFUSE_STATUSES:
            return (
                None,
                "Отмена заказа доступна только до старта работ (ждёт исполнителя).",
            )
        if status == "closed" and order.executor_telegram_id:
            settled = bool(app and (
                app.manager_panel.get("settlement_per_stage") and all(stage.get("paid_executor_at") for stage in app.payment_stages)
                or not app.payment_stages and app.manager_panel.get("executor_fee_kopecks") == 0
            ))
            order.status = "closed" if settled else "payout_pending"
        else:
            order.status = status
        if status == "closed" and order.executor_telegram_id and not any(p.get("order_id") == order.id for p in self.executor_payouts):
            from bot.executor_compensation import compensation_kopecks
            app = self.applications.get(order.application_id)
            amount = order.executor_payout_kopecks
            if amount is None:
                amount = compensation_kopecks(app.price_rub if app else None)
                order.executor_payout_kopecks = amount
            payout_status = "paid" if settled else "pending" if amount is not None else "amount_pending"
            self.executor_payouts.append({"id": uuid4().hex, "order_id": order.id, "executor_id": order.executor_telegram_id, "amount_kopecks": amount, "status": payout_status, "created_at": utc_now_iso()})
        if order.status == "payout_pending":
            self.save()
            return order, None
        self.cancel_tasks_for_entity(order_id)
        app = self.applications.get(order.application_id)
        if app and app.status not in self._TERMINAL_APP_STATUSES:
            if status == "closed":
                app.status = "closed"
                self.cancel_tasks_for_entity(app.id)
            elif status == "cancelled":
                app.status = "cancelled"
                self.cancel_tasks_for_entity(app.id)
        self.save()
        return order, None

    def complete_executor_payout(self, order_id: str, manager_id: int, *, payout_id: str | None = None) -> tuple[OrderDraft | None, str | None]:
        order = self.orders.get(order_id)
        payout = next((p for p in self.executor_payouts if p.get("order_id") == order_id and (p["id"] == payout_id if payout_id else p.get("status") != "paid")), None)
        allowed, _ = self.manager_may_act_on_order(order_id, manager_id)
        if not order or not allowed or not payout or (order.status != "payout_pending" and "stage" not in payout):
            return None, "Выплата недоступна"
        if any(d.get("status") == "open" for d in order.disputes):
            return None, "По заказу открыт спор: выплата приостановлена."
        if payout.get("status") != "requisites_confirmed" or not payout.get("receipt"):
            return None, "Нужны подтверждённые реквизиты и чек перевода"
        payout.update(status="paid", paid_at=utc_now_iso(), paid_by=manager_id, receipt_pending=True)
        app = self.applications.get(order.application_id)
        if "stage" in payout and app:
            app.payment_stages[payout["stage"]]["paid_executor_at"] = utc_now_iso()
            all_accepted = all(stage.get("status") == "accepted" for stage in app.payment_stages)
            all_paid = all(stage.get("paid_executor_at") for stage in app.payment_stages)
            if not all_accepted or not all_paid:
                self.save()
                return order, None
        order.status = "closed"
        self.cancel_tasks_for_entity(order_id)
        app = self.applications.get(order.application_id)
        if app and app.status not in self._TERMINAL_APP_STATUSES:
            app.status = "closed"
            self.cancel_tasks_for_entity(app.id)
        self.save()
        return order, None

    def manager_orders_archive(self) -> list[OrderDraft]:
        return sorted(
            [
                o
                for o in self.orders.values()
                if o.status in self._TERMINAL_ORDER_STATUSES
            ],
            key=lambda o: o.created_at,
            reverse=True,
        )

    def manager_new_pool_orders(self) -> list[OrderDraft]:
        """Общего пула заказов нет — только закрепление с заявки."""
        return []

    def manager_in_progress_orders(self, manager_telegram_id: int) -> list[OrderDraft]:
        apps = [
            o
            for o in self.orders.values()
            if o.status not in self._TERMINAL_ORDER_STATUSES
            and self.order_claimed_by(o.id) == manager_telegram_id
        ]
        apps.sort(key=lambda o: o.created_at, reverse=True)
        return apps

    def order_queue_entry(self, order_id: str) -> dict[str, Any] | None:
        order = self.orders.get(order_id)
        if not order or order.status in self._TERMINAL_ORDER_STATUSES:
            return None
        app = self.applications.get(order.application_id)
        client_msgs = (
            self.client_messages_for_app(order.application_id) if app else []
        )
        from bot.work_tasks import TASK_LABEL

        badges: list[str] = []
        for t in self.open_tasks_for_entity(order_id):
            if t.entity_type != "order":
                continue
            label = TASK_LABEL.get(t.task_type, t.task_type)
            if label not in badges:
                badges.append(label)
        return {
            "kind": "order",
            "order_id": order.id,
            "application_id": order.application_id,
            "customer_telegram_id": order.customer_telegram_id,
            "work_type": order.work_type_name,
            "topic": order.topic,
            "status": order.status,
            "badges": badges,
            "claimed_by": self.order_claimed_by(order.id),
            "preview": client_msgs[-1]["text"][:100] if client_msgs else "",
            "sort_at": order.created_at,
            "has_forum_topic": bool(app and app.forum_thread_id),
        }

    def forum_should_close(self, status: str) -> bool:
        return status in self._TERMINAL_APP_STATUSES

    def customer_orders(self, user_id: int) -> list[OrderDraft]:
        return sorted(
            [o for o in self.orders.values() if o.customer_telegram_id == user_id],
            key=lambda o: o.created_at,
            reverse=True,
        )

    def customer_orders_active(self, user_id: int) -> list[OrderDraft]:
        return [
            o
            for o in self.customer_orders(user_id)
            if o.status not in self._TERMINAL_ORDER_STATUSES
        ]

    def customer_orders_archive(self, user_id: int) -> list[OrderDraft]:
        return [
            o
            for o in self.customer_orders(user_id)
            if o.status in self._TERMINAL_ORDER_STATUSES
        ]

    def customer_applications(self, user_id: int) -> list[ApplicationDraft]:
        return [
            a
            for a in self.applications.values()
            if a.customer_telegram_id == user_id
        ]

    def bump_customer_unread(self, application_id: str) -> int:
        app = self.applications.get(application_id)
        if not app:
            return 0
        app.customer_unread_manager = max(0, app.customer_unread_manager) + 1
        self.save()
        return app.customer_unread_manager

    def mark_customer_read(
        self, application_id: str, *, count: int | None = None
    ) -> None:
        app = self.applications.get(application_id)
        if not app:
            return
        if not app.customer_unread_manager and not app.customer_notify_message_id:
            return
        if count is None:
            app.customer_unread_manager = 0
        else:
            app.customer_unread_manager = max(
                0, app.customer_unread_manager - max(0, count)
            )
        app.customer_notify_message_id = None
        self.save()

    def customer_unread_total(self, user_id: int) -> int:
        return sum(
            a.customer_unread_manager
            for a in self.customer_applications(user_id)
            if a.customer_unread_manager > 0
        )

    def customer_apps_active(self, user_id: int) -> list[ApplicationDraft]:
        """Отправленные заявки; черновики FSM («Новая заявка») не показываем."""
        return [
            a
            for a in self.customer_applications(user_id)
            if a.status != "draft" and a.status not in self._TERMINAL_APP_STATUSES
        ]

    def customer_apps_archive(self, user_id: int) -> list[ApplicationDraft]:
        return [
            a
            for a in self.customer_applications(user_id)
            if a.status in self._TERMINAL_APP_STATUSES
        ]

    def customer_apps_with_unread(self, user_id: int) -> list[ApplicationDraft]:
        apps = [
            a
            for a in self.customer_applications(user_id)
            if a.customer_unread_manager > 0
        ]
        return sorted(apps, key=lambda a: a.customer_unread_manager, reverse=True)

    _ACTIVE_CHAT_STATUSES = (
        "awaiting_price",
        "awaiting_payment",
        "in_progress",
        "draft",
    )
    _SUBMITTED_CHAT_STATUSES = (
        "awaiting_price",
        "awaiting_payment",
        "in_progress",
    )

    def active_customer_applications(self, user_id: int) -> list[ApplicationDraft]:
        return [
            a
            for a in self.customer_applications(user_id)
            if a.status in self._ACTIVE_CHAT_STATUSES
        ]

    def submitted_customer_applications(
        self, user_id: int
    ) -> list[ApplicationDraft]:
        """Отправленные заявки — для «Написать менеджеру» и диалога."""
        return [
            a
            for a in self.customer_applications(user_id)
            if a.status in self._SUBMITTED_CHAT_STATUSES
        ]

    def find_by_id_prefix(self, prefix: str) -> ApplicationDraft | None:
        for app in self.applications.values():
            if app.id.startswith(prefix):
                return app
        return None

    def find_by_forum_thread(self, thread_id: int | None) -> ApplicationDraft | None:
        if not thread_id:
            return None
        for app in self.applications.values():
            if app.forum_thread_id == thread_id:
                return app
        return None

    def push_customer_message(
        self,
        customer_telegram_id: int,
        text: str,
        *,
        kind: str = "manager",
        application_id: str | None = None,
    ) -> None:
        self.customer_inbox.setdefault(customer_telegram_id, []).append(
            {
                "kind": kind,
                "text": text,
                "application_id": application_id,
                "at": datetime.now(timezone.utc).isoformat(),
            }
        )
        self.save()

    def customer_messages(self, user_id: int, limit: int = 10) -> list[dict[str, Any]]:
        return list(self.customer_inbox.get(user_id, []))[-limit:]

    def client_messages_for_app(self, application_id: str) -> list[dict[str, Any]]:
        return [
            m
            for m in self.manager_inbox
            if m.get("type") == "message" and m.get("application_id") == application_id
        ]

    def ensure_conversation_msg_ids(self, application_id: str) -> None:
        changed = False
        for m in self.manager_inbox:
            if m.get("application_id") != application_id:
                continue
            if m.get("type") not in ("message", "manager_out"):
                continue
            if m.get("msg_id"):
                continue
            m["msg_id"] = new_conversation_msg_id()
            changed = True
        if changed:
            self.save()

    def inbox_row_by_msg_id(
        self, application_id: str, msg_id: str | None
    ) -> dict[str, Any] | None:
        if not msg_id:
            return None
        for m in self.manager_inbox:
            if m.get("application_id") != application_id:
                continue
            if m.get("msg_id") == msg_id:
                return m
        return None

    def customer_telegram_reply_target(
        self, application_id: str, reply_to_msg_id: str | None
    ) -> int | None:
        row = self.inbox_row_by_msg_id(application_id, reply_to_msg_id)
        if not row:
            return None
        mid = row.get("customer_telegram_message_id")
        if mid is None:
            return None
        try:
            return int(mid)
        except (TypeError, ValueError):
            return None

    def set_inbox_customer_telegram_message_id(
        self, msg_id: str, telegram_message_id: int
    ) -> None:
        for m in self.manager_inbox:
            if m.get("msg_id") == msg_id:
                m["customer_telegram_message_id"] = int(telegram_message_id)
                self.save()
                return

    def reply_preview_row(self, application_id: str, row: dict[str, Any]) -> dict[str, Any]:
        ref_id = row.get("reply_to_msg_id")
        if not ref_id:
            return row
        ref = self.inbox_row_by_msg_id(application_id, ref_id)
        if not ref:
            return row
        who = "client" if ref.get("type") == "message" else "manager"
        label = ref.get("label") if who == "manager" else "client"
        text = (ref.get("text") or "").strip()
        if len(text) > 220:
            text = text[:217] + "…"
        out = dict(row)
        out["reply_to"] = {
            "msg_id": ref_id,
            "who": who,
            "label": label or who,
            "text": text,
            "content_kind": ref.get("content_kind", ref.get("kind", "text")),
            "file_id": ref.get("file_id"),
        }
        return out

    def log_manager_out(
        self,
        application_id: str,
        text: str,
        *,
        customer_telegram_id: int,
        manager_telegram_id: int | None = None,
        kind: str = "text",
        file_id: str | None = None,
        attachment_name: str | None = None,
        reply_to_msg_id: str | None = None,
    ) -> str:
        msg_id = new_conversation_msg_id()
        entry: dict[str, Any] = {
            "type": "manager_out",
            "msg_id": msg_id,
            "application_id": application_id,
            "customer_telegram_id": customer_telegram_id,
            "text": text[:4000],
            "kind": kind,
            "at": utc_now_iso(),
        }
        if manager_telegram_id is not None:
            entry["manager_telegram_id"] = manager_telegram_id
        if file_id:
            entry["file_id"] = file_id
        if attachment_name and attachment_name.strip():
            entry["attachment_name"] = attachment_name.strip()[:200]
        if reply_to_msg_id:
            entry["reply_to_msg_id"] = reply_to_msg_id
        self.manager_inbox.append(entry)
        self.save()
        return msg_id

    @staticmethod
    def _legacy_inbox_body(text: str) -> str:
        """Убрать обёртку доставки из старых записей customer_inbox."""
        raw = (text or "").strip()
        if ":\n\n" in raw and raw.lower().startswith(("сообщение от менеджера", "менеджер согласовал")):
            return raw.split(":\n\n", 1)[-1].strip()
        lines = raw.split("\n", 1)
        if len(lines) > 1 and lines[0].lower().startswith("менеджер согласовал цену"):
            return lines[1].strip()
        return raw

    def conversation_for_application(
        self, application_id: str, *, limit: int | None = 25
    ) -> list[dict[str, Any]]:
        """Хронология переписки строго по одной заявке (источник: manager_inbox)."""
        self.ensure_conversation_msg_ids(application_id)
        rows: list[dict[str, Any]] = []
        for m in self.manager_inbox:
            if m.get("application_id") != application_id:
                continue
            t = m.get("type")
            if t == "message":
                row: dict[str, Any] = {
                    "at": m.get("at", ""),
                    "who": "client",
                    "label": m.get("from_role", "customer"),
                    "text": (m.get("text") or "").strip(),
                    "content_kind": m.get("content_kind", "text"),
                }
                if m.get("msg_id"):
                    row["msg_id"] = m["msg_id"]
                if m.get("reply_to_msg_id"):
                    row["reply_to_msg_id"] = m["reply_to_msg_id"]
                if m.get("file_id"):
                    row["file_id"] = m["file_id"]
                    row["msg_label"] = m.get("label", "")
                rows.append(self.reply_preview_row(application_id, row))
            elif t == "manager_out":
                kind = m.get("kind", "text")
                if kind == "payment_reject":
                    label = "отклонение оплаты"
                elif kind == "quote":
                    label = "цена"
                else:
                    label = "менеджер"
                row = {
                    "at": m.get("at", ""),
                    "who": "manager",
                    "label": label,
                    "text": (m.get("text") or "").strip(),
                    "manager_telegram_id": m.get("manager_telegram_id"),
                    "content_kind": (
                        kind
                        if kind in ("file", "photo", "video", "payment_reject")
                        else "text"
                    ),
                }
                if m.get("msg_id"):
                    row["msg_id"] = m["msg_id"]
                if m.get("reply_to_msg_id"):
                    row["reply_to_msg_id"] = m["reply_to_msg_id"]
                if m.get("file_id"):
                    row["file_id"] = m["file_id"]
                rows.append(self.reply_preview_row(application_id, row))
        has_manager_log = any(r["who"] == "manager" for r in rows)
        app = self.applications.get(application_id)
        if app and not has_manager_log:
            for m in self.customer_inbox.get(app.customer_telegram_id, []):
                if m.get("application_id") != application_id:
                    continue
                if m.get("kind") not in ("manager", "quote"):
                    continue
                rows.append(
                    {
                        "at": m.get("at", ""),
                        "who": "manager",
                        "label": "цена" if m.get("kind") == "quote" else "менеджер",
                        "text": self._legacy_inbox_body(m.get("text", "")),
                    }
                )
        rows.sort(key=lambda x: x.get("at") or "")
        if limit is None:
            return rows
        return rows[-limit:]

    _MANAGER_QUEUE_STATUSES = (
        "awaiting_price",
        "awaiting_payment",
        "payment_verification",
        "in_progress",
        "draft",
    )

    def manager_active_applications(self) -> list[ApplicationDraft]:
        return sorted(
            [
                a
                for a in self.applications.values()
                if a.status in self._MANAGER_QUEUE_STATUSES
            ],
            key=lambda a: a.created_at,
            reverse=True,
        )

    def manager_new_pool_applications(self) -> list[ApplicationDraft]:
        """Общий пул: отправлено клиентом, ещё никто не взял в работу."""
        return sorted(
            [
                a
                for a in self.applications.values()
                if a.status == "awaiting_price"
                and self.application_claimed_by(a.id) is None
            ],
            key=lambda a: a.created_at,
            reverse=True,
        )

    def manager_in_progress_applications(
        self, manager_telegram_id: int
    ) -> list[ApplicationDraft]:
        """Заявки, закреплённые за менеджером (не закрыты)."""
        apps = [
            a
            for a in self.applications.values()
            if a.status not in self._TERMINAL_APP_STATUSES
            and self.application_claimed_by(a.id) == manager_telegram_id
            and (not self.active_order_for_application(a.id) or (a.payment_stages and a.status == "awaiting_payment"))
        ]
        apps.sort(key=lambda a: a.created_at, reverse=True)
        return apps

    def manager_in_progress_items(
        self, manager_telegram_id: int
    ) -> list[dict[str, Any]]:
        """Строки «в работе» с бейджами задач (как в work_tasks)."""
        by_app = {
            it["application_id"]: it
            for it in self.queue_items()
            if it.get("kind") == "application"
        }
        items: list[dict[str, Any]] = []
        for app in self.manager_in_progress_applications(manager_telegram_id):
            if app.id in by_app:
                items.append(by_app[app.id])
            else:
                client_msgs = self.client_messages_for_app(app.id)
                items.append(
                    {
                        "kind": "application",
                        "application_id": app.id,
                        "customer_telegram_id": app.customer_telegram_id,
                        "work_type": app.work_type_name,
                        "topic": app.topic,
                        "status": app.status,
                        "badges": [],
                        "claimed_by": manager_telegram_id,
                        "preview": (
                            client_msgs[-1]["text"][:100] if client_msgs else ""
                        ),
                        "sort_at": app.created_at,
                        "has_forum_topic": bool(app.forum_thread_id),
                    }
                )
        items.sort(key=lambda x: x.get("sort_at") or "", reverse=True)
        return items

    def application_queue_entry(
        self, application_id: str
    ) -> dict[str, Any] | None:
        for it in self.queue_items():
            if (
                it.get("kind") == "application"
                and it["application_id"] == application_id
            ):
                return it
        app = self.applications.get(application_id)
        if not app or app.status in self._TERMINAL_APP_STATUSES:
            return None
        client_msgs = self.client_messages_for_app(application_id)
        return {
            "kind": "application",
            "application_id": app.id,
            "customer_telegram_id": app.customer_telegram_id,
            "work_type": app.work_type_name,
            "topic": app.topic,
            "status": app.status,
            "badges": [],
            "claimed_by": self.application_claimed_by(app.id),
            "preview": client_msgs[-1]["text"][:100] if client_msgs else "",
            "sort_at": app.created_at,
            "has_forum_topic": bool(app.forum_thread_id),
        }

    def orphan_client_messages(self) -> list[dict[str, Any]]:
        return [
            m
            for m in self.manager_inbox
            if m.get("type") == "message" and not m.get("application_id")
        ]

    def purge_orphan_inbox_messages(
        self, *, customer_telegram_id: int | None = None
    ) -> int:
        """Удалить сообщения без application_id (устаревший поток)."""
        keep: list[dict[str, Any]] = []
        removed = 0
        for m in self.manager_inbox:
            is_orphan = m.get("type") == "message" and not m.get(
                "application_id"
            )
            if not is_orphan:
                keep.append(m)
                continue
            if customer_telegram_id is not None and m.get(
                "from_telegram_id"
            ) != customer_telegram_id:
                keep.append(m)
                continue
            removed += 1
        if removed:
            self.manager_inbox = keep
            self.save()
        return removed

    def queue_items(self) -> list[dict[str, Any]]:
        """Очередь из work_tasks (§6.6) + сообщения без заявки."""
        from bot.work_tasks import OPEN_STATUSES, TASK_LABEL

        by_app: dict[str, dict[str, Any]] = {}
        for task in self.work_tasks.values():
            if task.status not in OPEN_STATUSES or task.entity_type != "application":
                continue
            app = self.applications.get(task.entity_id)
            if not app or app.status in self._TERMINAL_APP_STATUSES:
                continue
            entry = by_app.get(app.id)
            if not entry:
                client_msgs = self.client_messages_for_app(app.id)
                entry = {
                    "kind": "application",
                    "application_id": app.id,
                    "customer_telegram_id": app.customer_telegram_id,
                    "work_type": app.work_type_name,
                    "topic": app.topic,
                    "status": app.status,
                    "badges": [],
                    "task_types": [],
                    "task_ids": [],
                    "claimed_by": None,
                    "preview": "",
                    "sort_at": task.updated_at,
                    "has_forum_topic": bool(app.forum_thread_id),
                }
                by_app[app.id] = entry
                if client_msgs:
                    entry["preview"] = client_msgs[-1]["text"][:100]
            label = TASK_LABEL.get(task.task_type, task.task_type)
            if label not in entry["badges"]:
                entry["badges"].append(label)
            entry["task_types"].append(task.task_type)
            entry["task_ids"].append(task.id)
            if task.claimed_by:
                entry["claimed_by"] = task.claimed_by
            if task.updated_at > entry["sort_at"]:
                entry["sort_at"] = task.updated_at
            if task.preview and not entry["preview"]:
                entry["preview"] = task.preview[:100]
        items = list(by_app.values())
        for m in self.orphan_client_messages():
            items.append(
                {
                    "kind": "orphan_message",
                    "customer_telegram_id": m.get("from_telegram_id"),
                    "preview": m.get("text", "")[:100],
                    "sort_at": m.get("at", ""),
                }
            )
        items.sort(key=lambda x: x.get("sort_at") or "", reverse=True)
        return items

    def update_payment_form(
        self,
        app_id: str,
        price_rub: int,
        *,
        payment_requisites: str = "",
    ) -> ApplicationDraft | None:
        """awaiting_payment без открытой проверки — обновить сумму и реквизиты."""
        app = self.applications.get(app_id)
        if not app or app.status != "awaiting_payment":
            return None
        if self.has_open_payment_verify(app_id):
            return None
        if app.payment_stages:
            return None
        app.price_rub = int(price_rub)
        app.payment_requisites = (payment_requisites or "").strip()[:2000]
        app.quoted_at = utc_now_iso()
        app.payment_reject_note = None
        self.save()
        return app

    def set_quoted(
        self,
        app_id: str,
        price_rub: int,
        *,
        payment_requisites: str = "",
        payment_stages: list[dict[str, Any]] | None = None,
    ) -> ApplicationDraft | None:
        app = self.applications.get(app_id)
        if not app:
            return None
        if payment_stages is not None:
            valid_stages = all(
                isinstance(stage.get("amount_rub"), int)
                and stage["amount_rub"] > 0
                and str(stage.get("description", "")).strip()
                for stage in payment_stages
            )
            if not 2 <= len(payment_stages) <= 30 or not valid_stages:
                return None
            if sum(stage["amount_rub"] for stage in payment_stages) != price_rub:
                return None
            app.payment_stages = [
                {
                    **{key: stage[key] for key in ("id", "name", "executor_fee_kopecks", "customer_deadline", "executor_deadline") if key in stage},
                    "description": str(stage["description"]).strip()[:1000],
                    "amount_rub": stage["amount_rub"],
                    "status": "awaiting_payment" if index == 0 else "pending",
                }
                for index, stage in enumerate(payment_stages)
            ]
            app.current_stage = 0
        app.status = "awaiting_payment"
        app.price_rub = int(price_rub)
        app.payment_requisites = (payment_requisites or "").strip()[:2000]
        app.quoted_at = utc_now_iso()
        app.payment_reject_note = None
        self.complete_tasks(app_id, task_types={"quote"})
        self.save()
        return app

    def accept_order_stage(self, order_id: str) -> tuple[OrderDraft | None, str | None]:
        order = self.orders.get(order_id)
        app = self.applications.get(order.application_id) if order else None
        if not order or not app or not app.payment_stages or order.status != "delivered":
            return None, "Приёмка части недоступна"
        if any(d.get("status") == "open" for d in order.disputes):
            return None, "По заказу открыт спор"
        stage = app.payment_stages[app.current_stage]
        if stage.get("status") != "in_progress":
            return None, "Часть уже принята"
        stage.update(status="accepted", accepted_at=utc_now_iso())
        if app.manager_panel.get("settlement_per_stage"):
            stage["executor_id"] = stage.get("executor_id") or order.executor_telegram_id
            if not any(p.get("order_id") == order.id and p.get("stage") == app.current_stage for p in self.executor_payouts):
                amount = stage["executor_fee_kopecks"]
                self.executor_payouts.append({
                    "id": uuid4().hex, "order_id": order.id, "stage": app.current_stage,
                    "executor_id": stage["executor_id"], "amount_kopecks": amount,
                    "status": "pending" if amount else "paid", "created_at": utc_now_iso(),
                })
                if amount == 0:
                    stage["paid_executor_at"] = utc_now_iso()
        if app.current_stage == len(app.payment_stages) - 1:
            order.customer_accepted_at = utc_now_iso()
            return self.terminalize_order(order.id, status="closed")
        app.current_stage += 1
        app.payment_stages[app.current_stage]["status"] = "awaiting_payment"
        app.payment_stages[app.current_stage]["customer_notice_pending"] = True
        app.payment_receipt = None
        app.payment_reject_note = None
        app.status = "awaiting_payment"
        app.quoted_at = utc_now_iso()
        app.reminder_flags = {}
        order.status = "awaiting_stage_payment"
        order.review_deadline_at = None
        order.review_notice_pending = False
        order.review_requested_at = None
        order.review_delivery_token = None
        order.review_opened_token = None
        order.review_opened_indices = []
        self.save()
        return order, None

    # --- Отмена и возврат после оплаты -------------------------------------

    _ORDER_MAY_CANCEL_PAID = frozenset(
        {"awaiting_executor", "in_progress", "reassignment_pending", "quality_review", "awaiting_stage_payment"}
    )

    @staticmethod
    def _default_order_deadline(app: "ApplicationDraft") -> str | None:
        """Срок заказа по умолчанию: срок заказчика минус сутки запаса."""
        raw = app.customer_deadline_at
        if not raw:
            return None
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except (ValueError, TypeError):
            return None
        if dt.tzinfo is None:
            return None
        dt = dt.astimezone(timezone.utc)
        internal = dt - timedelta(days=1)
        if internal > datetime.now(timezone.utc) + timedelta(hours=12):
            return internal.isoformat()
        return dt.isoformat()

    def request_order_cancel(
        self, order_id: str, customer_id: int, reason: str
    ) -> tuple[OrderDraft | None, str | None]:
        """Заказчик просит отменить оплаченный заказ; решает менеджер."""
        order = self.orders.get(order_id)
        if not order or order.customer_telegram_id != int(customer_id):
            return None, "Заказ не найден"
        if order.status not in self._ORDER_MAY_CANCEL_PAID:
            return None, "На этом этапе отмена недоступна — напишите менеджеру."
        if any(d.get("status") == "open" for d in order.disputes):
            return None, "По заказу открыт спор — решение примет менеджер."
        if order.cancel_request and order.cancel_request.get("status") == "pending":
            return None, "Запрос на отмену уже отправлен менеджеру."
        reason = (reason or "").strip()
        if len(reason) < 5:
            return None, "Опишите причину подробнее (минимум 5 символов)."
        order.cancel_request = {
            "status": "pending",
            "reason": reason[:1000],
            "at": utc_now_iso(),
            "manager_notified": False,
        }
        task = self._create_work_task(
            "cancel_request",
            "order",
            order.id,
            priority=25,
            preview=f"Запрос на отмену: {reason[:80]}",
            save=False,
        )
        if order.manager_telegram_id:
            task.status = "claimed"
            task.claimed_by = order.manager_telegram_id
            task.updated_at = utc_now_iso()
        self.save()
        return order, None

    def decline_cancel_request(
        self, order_id: str, manager_id: int, note: str = ""
    ) -> tuple[OrderDraft | None, str | None]:
        order = self.orders.get(order_id)
        allowed, tip = self.manager_may_act_on_order(order_id, manager_id)
        if not order or not allowed:
            return None, tip or "Заказ не найден"
        req = order.cancel_request
        if not req or req.get("status") != "pending":
            return None, "Нет активного запроса на отмену"
        req.update(
            status="declined",
            decided_at=utc_now_iso(),
            decided_by=manager_id,
            note=(note or "").strip()[:500],
            customer_notified=False,
        )
        self.complete_tasks(order_id, task_types={"cancel_request"})
        self.save()
        return order, None

    def cancel_paid_order(
        self,
        order_id: str,
        manager_id: int,
        *,
        reason: str,
        refund_rub: int | None = None,
    ) -> tuple[OrderDraft | None, str | None]:
        """Отмена оплаченного заказа → статус refund_pending (ждёт возврата денег)."""
        order = self.orders.get(order_id)
        allowed, tip = self.manager_may_act_on_order(order_id, manager_id)
        if not order or not allowed:
            return None, tip or "Заказ не найден"
        if order.status not in self._ORDER_MAY_CANCEL_PAID:
            return None, "На этом этапе заказ отменить нельзя"
        reason = (reason or "").strip()
        if len(reason) < 3:
            return None, "Укажите причину отмены"
        app = self.applications.get(order.application_id)
        paid_amount = sum(s["amount_rub"] for s in app.payment_stages if s.get("paid_at")) if app and app.payment_stages else (app.price_rub if app else None)
        amount = refund_rub if refund_rub is not None else paid_amount
        if amount is not None and amount < 0:
            return None, "Сумма возврата не может быть отрицательной"
        now = utc_now_iso()
        executor_id = order.executor_telegram_id
        for o in self.executor_offers:
            if o.get("order_id") == order.id and o.get("status") == "pending":
                o["status"] = "expired"
                o["responded_at"] = now
        if order.cancel_request and order.cancel_request.get("status") == "pending":
            order.cancel_request.update(
                status="approved", decided_at=now, decided_by=manager_id,
                customer_notified=False,
            )
        order.refund = {
            "status": "pending",
            "reason": reason[:1000],
            "amount_rub": amount,
            "requested_by": manager_id,
            "at": now,
            "customer_notified": False,
            "executor_id": executor_id,
            "executor_notified": executor_id is None,
        }
        order.status = "refund_pending"
        if app and app.payment_stages:
            app.status = "in_progress"
            app.payment_stages[app.current_stage]["customer_notice_pending"] = False
            self.cancel_tasks_for_entity(app.id)
        self.cancel_tasks_for_entity(order_id)
        task = self._create_work_task(
            "refund",
            "order",
            order.id,
            priority=30,
            preview=f"Вернуть оплату: {amount if amount is not None else '?'} ₽",
            save=False,
        )
        task.status = "claimed"
        task.claimed_by = manager_id
        task.updated_at = now
        self.save()
        return order, None

    def complete_refund(
        self, order_id: str, manager_id: int, note: str = ""
    ) -> tuple[OrderDraft | None, str | None]:
        order = self.orders.get(order_id)
        allowed, tip = self.manager_may_act_on_order(order_id, manager_id)
        if not order or not allowed:
            return None, tip or "Заказ не найден"
        if order.status != "refund_pending" or not order.refund:
            return None, "Возврат не запрошен"
        now = utc_now_iso()
        order.refund.update(
            status="paid",
            paid_at=now,
            paid_by=manager_id,
            note=(note or "").strip()[:500],
            customer_done_notified=False,
        )
        order.status = "cancelled"
        self.cancel_tasks_for_entity(order_id)
        app = self.applications.get(order.application_id)
        if app and app.status not in self._TERMINAL_APP_STATUSES:
            app.status = "cancelled"
            self.cancel_tasks_for_entity(app.id)
        self.save()
        return order, None

    def resend_offers(
        self, order_id: str, manager_id: int
    ) -> tuple[list[dict], str | None]:
        """Повторить рассылку: снять старые отказы и просрочки, разослать заново."""
        order = self.orders.get(order_id)
        allowed, tip = self.manager_may_act_on_order(order_id, manager_id)
        if not order or not allowed:
            return [], tip or "Заказ не найден"
        if order.status != "awaiting_executor":
            return [], "Заказ уже не ждёт исполнителя"
        for o in self.executor_offers:
            if o.get("order_id") == order.id and o.get("status") in ("rejected", "expired"):
                o["status"] = "archived"
        order.reminder_flags.pop("offers_stuck", None)
        from bot.executor_offers import create_offers_for_order

        created = create_offers_for_order(self, order.id)
        self.save()
        if not created:
            return [], "Некого оповестить: проверьте EXECUTOR_TELEGRAM_IDS и роли исполнителей"
        return created, None


store = MemoryStore()
