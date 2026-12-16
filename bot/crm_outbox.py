"""Backward-compatible re-export of the CRM outbox helpers."""
from services.crm.infrastructure.messaging.outbox_repository import (  # noqa: F401
    append_manager_outbox,
    outbox_delivery_finished,
    outbox_delivery_failed,
    outbox_delivery_cancelled,
    hydrate_outbox_from_pg,
)
