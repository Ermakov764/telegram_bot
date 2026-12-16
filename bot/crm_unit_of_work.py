"""Backward-compatible dynamic re-export of the CRM unit of work."""
from services.crm.infrastructure.database import unit_of_work as _unit


def __getattr__(name):
    return getattr(_unit, name)
