"""Nonce replay protection is scoped to the service key, not global.

The composite key ``(kid, nonce)`` lets two services generate the same nonce
string independently while still rejecting a replay within one service.
"""
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from bot import crm_db
from bot.crm_service_models import ServiceNonce


def _engine(tmp_path):
    return create_engine(f"sqlite:///{tmp_path / 'nonce.db'}")


def test_service_nonce_primary_key_is_composite(tmp_path):
    engine = _engine(tmp_path)
    try:
        crm_db.Base.metadata.create_all(engine)
        pk = inspect(engine).get_pk_constraint("crm_service_nonces")
        assert sorted(pk["constrained_columns"]) == ["kid", "nonce"]
    finally:
        engine.dispose()


def test_same_nonce_allowed_across_keys_but_not_within_key(tmp_path):
    engine = _engine(tmp_path)
    try:
        crm_db.Base.metadata.create_all(engine)
        factory = sessionmaker(engine, expire_on_commit=False)
        now = datetime.now(timezone.utc)
        with factory.begin() as db:
            db.add(ServiceNonce(kid="key-a", nonce="shared", created_at=now))
            db.add(ServiceNonce(kid="key-b", nonce="shared", created_at=now))
        with factory.begin() as db:
            db.add(ServiceNonce(kid="key-a", nonce="shared", created_at=now))
            with pytest.raises(IntegrityError):
                db.flush()
    finally:
        engine.dispose()
