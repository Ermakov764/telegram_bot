"""Backward-compatible dynamic re-export of conversations."""
from services.crm.infrastructure.database import conversations as _m


def __getattr__(name):
    return getattr(_m, name)
