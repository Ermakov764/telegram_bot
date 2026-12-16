"""Backward-compatible re-export of the CRM idempotent response journal."""
from services.crm.infrastructure.database.idempotency import (  # noqa: F401
    load_response,
    save_response,
)

