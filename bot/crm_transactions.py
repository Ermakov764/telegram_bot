"""Transaction ownership shared by CRM repositories and legacy SQL adapters."""
from contextvars import ContextVar
from contextlib import contextmanager
from dataclasses import dataclass

_current_session = ContextVar("crm_transaction_session", default=None)


@dataclass
class SessionBinding:
    session: object
    active: bool = True


class BorrowedSession:
    """Prevent a helper from committing or closing its caller's transaction."""

    def __init__(self, session):
        self.session = session

    def __getattr__(self, name):
        return getattr(self.session, name)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def commit(self):
        self.session.flush()

    def close(self):
        pass


def current_session():
    binding = _current_session.get()
    return binding.session if binding is not None and binding.active else None


@contextmanager
def bind_session(session):
    binding = SessionBinding(session)
    token = _current_session.set(binding)
    try:
        yield session
    finally:
        binding.active = False
        _current_session.reset(token)
