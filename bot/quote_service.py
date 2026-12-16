"""Backward-compatible dynamic re-export of quote."""
from services.crm.modules.applications import quote as _m


def __getattr__(attr):
    return getattr(_m, attr)
