"""Backward-compatible dynamic re-export of schedule."""
from services.crm.modules.finance import schedule as _m


def __getattr__(attr):
    return getattr(_m, attr)
