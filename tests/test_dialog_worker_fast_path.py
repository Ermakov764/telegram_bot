"""The dialog worker must not load the whole CRM state for an idle poll."""
import asyncio
from types import SimpleNamespace

import pytest


class _FakeSession:
    def __init__(self, scalar_value):
        self._scalar = scalar_value

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def scalar(self, statement):
        return self._scalar


def _patch_peek(monkeypatch, has_work):
    from services.crm.infrastructure.database import engine as crm_engine

    monkeypatch.setattr(crm_engine, "independent_session",
                        lambda: _FakeSession(1 if has_work else None))


def test_empty_inbox_skips_crm_transaction(monkeypatch):
    import bot.crm_dialog_worker as worker

    _patch_peek(monkeypatch, has_work=False)
    entered = []

    def boom():
        entered.append(True)
        raise AssertionError("transaction must not be entered for an idle poll")

    monkeypatch.setattr(worker, "transaction", boom)
    assert asyncio.run(worker.process_next(SimpleNamespace(), SimpleNamespace(id=1))) is False
    assert entered == []


def test_pending_inbox_enters_crm_transaction(monkeypatch):
    import bot.crm_dialog_worker as worker

    _patch_peek(monkeypatch, has_work=True)

    def probe():
        raise RuntimeError("entered")

    monkeypatch.setattr(worker, "transaction", probe)
    with pytest.raises(RuntimeError, match="entered"):
        asyncio.run(worker.process_next(SimpleNamespace(), SimpleNamespace(id=1)))
