"""Backward-compatible re-export of the manager outbox contracts."""
from services.crm.infrastructure.messaging.outbox import (  # noqa: F401
    ManagerEventKind,
    CURRENT_EVENT_VERSION,
    OutboxEvent,
    QuoteEvent,
    TextEvent,
    ReceiptEvent,
)


