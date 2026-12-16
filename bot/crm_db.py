"""Backward-compatible dynamic re-export of the CRM database engine and models.

Attribute access is delegated at runtime (PEP 562) so tests that monkeypatch the
canonical ``services.crm.infrastructure.database.engine`` module keep working through
this legacy import path.
"""
from services.crm.infrastructure.database import engine as _engine


def __getattr__(name):
    return getattr(_engine, name)
