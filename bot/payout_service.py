"""Backward-compatible dynamic re-export of payouts."""
from services.crm.modules.finance import payouts as _m


def __getattr__(attr):
    return getattr(_m, attr)
