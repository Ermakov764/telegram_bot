"""Request-scoped CRM working sets committed atomically to PostgreSQL."""
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import asyncio
import time
from weakref import WeakKeyDictionary

from sqlalchemy import text

from bot import crm_db
from bot.crm_repositories import CRMRepository
from bot.observability import add_metric
from bot.crm_transactions import bind_session

# Shared across API, Telegram and workers, including separate backend processes.
CRM_LOCK_ID = 718420031
_locks = WeakKeyDictionary()
_current = ContextVar("crm_working_set", default=None)


@dataclass
class WorkingSet:
    state: object
    repository: CRMRepository
    rollback_only: bool = False
    active: bool = True


def current_working_set():
    value = _current.get()
    if value is None or not value.active:
        raise RuntimeError("CRM access requires an active unit of work")
    return value


async def acquire_database_lock(db, *, timeout=30):
    if db.bind.dialect.name != "postgresql":
        return
    started = time.monotonic()
    deadline = started + timeout
    while not db.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": CRM_LOCK_ID}):
        if time.monotonic() >= deadline:
            add_metric("crm_lock_timeouts_total")
            raise TimeoutError("CRM transaction lock timed out")
        await asyncio.sleep(0.05)
    add_metric("crm_lock_wait_seconds_total", time.monotonic() - started)
    add_metric("crm_lock_acquisitions_total")


class PostgresStore:
    """Resolve existing domain operations against the current transaction's state."""

    def __getattr__(self, name):
        return getattr(current_working_set().state, name)

    def __setattr__(self, name, value):
        setattr(current_working_set().state, name, value)

    def save(self):
        work = current_working_set()
        work.repository.save(work.state.payload(include_deferred=False))

    @asynccontextmanager
    async def transaction(self):
        from bot.storage import CRMState

        active = _current.get()
        if active is not None and active.active:
            try:
                yield active
            except BaseException:
                active.rollback_only = True
                raise
            return
        loop = asyncio.get_running_loop()
        lock = _locks.setdefault(loop, asyncio.Lock())
        async with lock:
            crm_db.init_crm_db()
            if not crm_db.crm_pg_enabled():
                raise RuntimeError("CRM_DATABASE_URL is required; initialize CRM with scripts/migrate_crm_core.py")
            with crm_db.session() as db, db.begin(), bind_session(db):
                await acquire_database_lock(db)
                repository = CRMRepository(db)
                state = CRMState()
                raw = repository.load(include_conversations=False)
                state._load_core(raw)
                state._load_admin(raw)
                state._load_executor_owner(raw)
                state._load_audit(raw)
                from bot.crm_conversations import defer_conversations

                defer_conversations(state, repository)
                state._migrate_payment_schedules()
                work = WorkingSet(state, repository)
                token = _current.set(work)
                try:
                    yield work
                    if work.rollback_only:
                        db.rollback()
                    else:
                        from bot.crm_financial_registry import synchronize

                        synchronize(db, state)
                        repository.save(state.payload(include_deferred=False))
                        if repository.changed:
                            repository.revision().version += 1
                finally:
                    work.active = False
                    _current.reset(token)


@asynccontextmanager
async def transaction():
    """Runtime transaction boundary, with a no-op adapter for isolated local tests."""
    from bot.storage import store

    if isinstance(store, PostgresStore):
        async with store.transaction() as work:
            yield work
    else:
        yield None


class TelegramCRMTransaction:
    async def __call__(self, handler, event, data):
        async with transaction() as work:
            if work is not None and await _already_processed(event):
                add_metric("telegram_updates_duplicate_total")
                return None
            return await handler(event, data)


async def _already_processed(event) -> bool:
    """Record the Telegram update id inside the business transaction.

    A redelivered update finds its row and is skipped. If the handler fails, the transaction
    rolls back together with the row, so a later delivery of the same update is processed.
    """
    from bot.crm_service_models import ProcessedUpdate
    from bot.crm_transactions import current_session

    update_id = getattr(event, "update_id", None)
    db = current_session()
    if update_id is None or db is None:
        return False
    if db.get(ProcessedUpdate, int(update_id)) is not None:
        return True
    db.add(ProcessedUpdate(update_id=int(update_id)))
    db.flush()
    return False
