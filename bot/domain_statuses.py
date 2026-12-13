"""Persisted status codes shared by storage, domain services and adapters."""
from enum import StrEnum


class ApplicationStatus(StrEnum):
    DRAFT = "draft"
    AWAITING_PRICE = "awaiting_price"
    QUOTE_SENT = "quote_sent"
    NEEDS_MATERIALS = "needs_materials"
    AWAITING_REQUISITES = "awaiting_requisites"
    AWAITING_PAYMENT = "awaiting_payment"
    PAYMENT_VERIFICATION = "payment_verification"
    IN_PROGRESS = "in_progress"
    CLOSED = "closed"
    CANCELLED = "cancelled"


class OrderStatus(StrEnum):
    AWAITING_STAGE_PAYMENT = "awaiting_stage_payment"
    AWAITING_FINAL_PAYMENT = "awaiting_final_payment"
    FINAL_PAYMENT_VERIFICATION = "final_payment_verification"
    AWAITING_EXECUTOR = "awaiting_executor"
    IN_PROGRESS = "in_progress"
    REVISION = "revision"
    QUALITY_REVIEW = "quality_review"
    REASSIGNMENT_PENDING = "reassignment_pending"
    QUALITY_ACCEPTED = "quality_accepted"
    DELIVERED = "delivered"
    PAYOUT_PENDING = "payout_pending"
    REFUND_PENDING = "refund_pending"
    CLOSED = "closed"
    CANCELLED = "cancelled"


class TaskStatus(StrEnum):
    QUEUED = "queued"
    CLAIMED = "claimed"
    DONE = "done"
    CANCELLED = "cancelled"


TERMINAL_STATUSES = frozenset({OrderStatus.CLOSED.value, OrderStatus.CANCELLED.value})
