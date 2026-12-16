"""Persisted application, order and task models, independent of storage backends."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from bot.domain_statuses import ApplicationStatus, OrderStatus, TaskStatus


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
    status: str = ApplicationStatus.DRAFT.value
    draft_version: int = 0
    customer_number: str = ""
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    customer_unread_manager: int = 0
    customer_notify_message_id: int | None = None
    draft_attachments: list[dict[str, Any]] = field(default_factory=list)
    payment_receipt: dict[str, Any] | None = None
    payment_receipt_version: str = ""
    payment_receipt_uploads: dict[str, dict[str, Any]] = field(default_factory=dict)
    price_rub: int | None = None
    payment_requisites: str = ""
    quoted_at: str | None = None
    quote_sent_at: str | None = None
    quote_accepted_at: str | None = None
    quote_acceptance_required: bool = False
    quote_snapshot: dict[str, Any] = field(default_factory=dict)
    first_paid_at: str | None = None
    payment_reject_note: str | None = None
    payment_reject_history: list[dict[str, Any]] = field(default_factory=list)
    payment_stages: list[dict[str, Any]] = field(default_factory=list)
    payment_schedule: list[dict[str, Any]] = field(default_factory=list)
    schedule_mode: str = "auto"
    materials_request: dict[str, Any] = field(default_factory=dict)
    current_stage: int = 0
    reminder_flags: dict[str, str] = field(default_factory=dict)
    manager_panel: dict[str, Any] = field(default_factory=dict)

    def customer_requisites(self) -> str:
        template = self.manager_panel.get("requisites_template") or self.payment_requisites or ""
        replacements = {
            "{amount}": str(self.amount_due() or ""),
            "{order}": self.manager_panel.get("order_number") or self.id[:8],
            "{customer}": self.manager_panel.get("customer_name") or str(self.customer_telegram_id),
        }
        for key, value in replacements.items():
            template = template.replace(key, value)
        return template.strip()

    def amount_due(self) -> int | None:
        schedule = self.payment_schedule or self.payment_stages
        if schedule:
            index = min(max(0, int(self.current_stage or 0)), len(schedule) - 1)
            stage = schedule[index]
            return max(
                0,
                int(stage.get("amount_rub") or 0)
                - int(stage.get("confirmed_amount_rub") or 0)
                - int(stage.get("credited_rub") or 0),
            )
        return self.price_rub


@dataclass
class OrderDraft:
    id: str
    application_id: str
    customer_telegram_id: int
    number: str = ""
    work_type_code: str = ""
    work_type_name: str = ""
    topic: str = ""
    description: str = ""
    parts_count: int = 0
    status: str = OrderStatus.AWAITING_EXECUTOR.value
    manager_telegram_id: int | None = None
    executor_telegram_id: int | None = None
    created_at: str = field(default_factory=utc_now_iso)
    deadline_at: str | None = None
    reminder_flags: dict[str, str] = field(default_factory=dict)
    executor_accepted_at: str | None = None
    executor_acceptance_seen: bool = True
    executor_notice_message_id: int | None = None
    executor_notice_delivery: dict[str, Any] = field(default_factory=dict)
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
    status: str = TaskStatus.QUEUED.value
    claimed_by: int | None = None
    preview: str = ""
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
