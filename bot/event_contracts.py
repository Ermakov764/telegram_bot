"""Backward-compatible re-export of the CRM messaging event contracts."""
from services.crm.infrastructure.messaging.events import (  # noqa: F401
    EVENT_SCHEMA_VERSION,
    PersistedEvent,
    AuditEvent,
    StatusEvent,
    TaskEvent,
    ManagerNotification,
)

