"""Backward-compatible dynamic re-export of service_models."""
from services.crm.infrastructure.database import service_models as _m


def __getattr__(name):
    return getattr(_m, name)
