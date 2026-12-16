"""Backward-compatible dynamic re-export of telegram_inbox_models."""
from services.crm.infrastructure.database import telegram_inbox_models as _m


def __getattr__(name):
    return getattr(_m, name)
