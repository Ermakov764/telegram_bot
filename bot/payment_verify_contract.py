"""Backward-compatible dynamic re-export of payment_verify."""
from services.crm.modules.finance import payment_verify as _m


def __getattr__(attr):
    return getattr(_m, attr)
