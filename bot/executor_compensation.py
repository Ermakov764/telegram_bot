"""Backward-compatible dynamic re-export of compensation."""
from services.crm.modules.finance import compensation as _m


def __getattr__(attr):
    return getattr(_m, attr)
