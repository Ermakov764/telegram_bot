"""Backward-compatible dynamic re-export of the CRM row repositories."""
from services.crm.infrastructure.database import repository as _repo


def __getattr__(name):
    return getattr(_repo, name)
