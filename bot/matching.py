"""Backward-compatible dynamic re-export of matching."""
from services.crm.modules.matching import service as _m


def __getattr__(attr):
    return getattr(_m, attr)
