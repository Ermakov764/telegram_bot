"""Backward-compatible dynamic re-export of disputes."""
from services.crm.modules.orders import disputes as _m


def __getattr__(attr):
    return getattr(_m, attr)
