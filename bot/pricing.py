"""Backward-compatible dynamic re-export of pricing."""
from services.crm.modules.finance import pricing as _m


def __getattr__(attr):
    return getattr(_m, attr)
