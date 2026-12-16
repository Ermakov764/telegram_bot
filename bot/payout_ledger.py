"""Backward-compatible dynamic re-export of ledger."""
from services.crm.modules.finance import ledger as _m


def __getattr__(attr):
    return getattr(_m, attr)
