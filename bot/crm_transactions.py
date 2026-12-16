"""Backward-compatible re-export of the CRM transaction context."""
from services.crm.infrastructure.database.transactions import (  # noqa: F401
    SessionBinding,
    BorrowedSession,
    current_session,
    bind_session,
)

