"""Persisted manager outbox contracts. Existing rows without a version are v1."""
from typing import Literal, NotRequired, TypedDict


ManagerEventKind = Literal["quote", "text", "receipt", "manager_materials"]
CURRENT_EVENT_VERSION = 1


class OutboxEvent(TypedDict):
    id: str
    pending: bool
    kind: ManagerEventKind
    schema_version: NotRequired[int]


class QuoteEvent(OutboxEvent):
    unread_recorded: NotRequired[bool]


class TextEvent(OutboxEvent):
    recipient: int
    text: str


class ReceiptEvent(TextEvent):
    receipt: dict

