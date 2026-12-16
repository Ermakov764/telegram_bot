"""Persisted manager outbox contracts. Existing rows without a version are v1."""
from typing import Literal, NotRequired

from services.crm.infrastructure.messaging.events import EVENT_SCHEMA_VERSION, PersistedEvent


ManagerEventKind = Literal["quote", "text", "receipt", "manager_materials", "payment_decision", "application_terminal"]
CURRENT_EVENT_VERSION = EVENT_SCHEMA_VERSION


class OutboxEvent(PersistedEvent):
    pending: bool
    kind: ManagerEventKind


class QuoteEvent(OutboxEvent):
    unread_recorded: NotRequired[bool]


class TextEvent(OutboxEvent):
    recipient: int
    text: str


class ReceiptEvent(TextEvent):
    receipt: dict
