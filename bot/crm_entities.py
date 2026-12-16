"""Backward-compatible dynamic re-export of entities."""
from services.crm.infrastructure.database import entities as _m


def __getattr__(name):
    return getattr(_m, name)
