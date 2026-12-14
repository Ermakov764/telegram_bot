"""Transaction ownership shared by CRM repositories and legacy SQL adapters."""
from contextvars import ContextVar
from contextlib import contextmanager

_current_session = ContextVar("crm_transaction_session", default=None)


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
    return _current_session.get()


@contextmanager
def bind_session(session):
    token = _current_session.set(session)
    try:
        yield session
    finally:
        _current_session.reset(token)
