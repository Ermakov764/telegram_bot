"""Backward-compatible dynamic re-export of core_models."""
from services.crm.infrastructure.database import core_models as _m


def __getattr__(name):
    return getattr(_m, name)
