"""Optional PostgreSQL persistence for CRM outbox and command journal (CRM-06/08)."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from bot.config import settings

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

log = logging.getLogger(__name__)

try:
    from sqlalchemy import (
        JSON,
        BigInteger,
        Boolean,
        DateTime,
        Index,
        Integer,
        String,
        Text,
        create_engine,
        delete,
        func,
        inspect,
        select,
        text,
    )
    from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
except ImportError:  # pragma: no cover - optional until CRM_DATABASE_URL is used
    JSON = BigInteger = Boolean = DateTime = Index = Integer = String = Text = None  # type: ignore
    create_engine = delete = func = inspect = select = text = None  # type: ignore
    DeclarativeBase = Mapped = mapped_column = sessionmaker = None  # type: ignore


if DeclarativeBase is not None:

    class Base(DeclarativeBase):
        pass

    class OutboxRow(Base):
        __tablename__ = "crm_outbox_events"

        id: Mapped[str] = mapped_column(String(64), primary_key=True)
        application_id: Mapped[str] = mapped_column(String(80), index=True)
        kind: Mapped[str] = mapped_column(String(32))
        payload: Mapped[dict] = mapped_column(JSON)
        status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
        attempts: Mapped[int] = mapped_column(Integer, default=0)
        last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
        created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
        updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    class StoreSnapshotRow(Base):
        __tablename__ = "crm_store_snapshot"

        id: Mapped[str] = mapped_column(String(32), primary_key=True)
        payload: Mapped[dict] = mapped_column(JSON)
        store_rev: Mapped[str | None] = mapped_column(Text, nullable=True)
        updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    class ApplicationEntity(Base):
        __tablename__ = "crm_applications"

        id: Mapped[str] = mapped_column(String(80), primary_key=True)
        customer_telegram_id: Mapped[int] = mapped_column(Integer, index=True)
        status: Mapped[str] = mapped_column(String(32), index=True)
        body: Mapped[dict] = mapped_column(JSON)
        updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    class OrderEntity(Base):
        __tablename__ = "crm_orders"

        id: Mapped[str] = mapped_column(String(80), primary_key=True)
        application_id: Mapped[str] = mapped_column(String(80), index=True)
        status: Mapped[str] = mapped_column(String(32), index=True)
        body: Mapped[dict] = mapped_column(JSON)
        updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    class WorkTaskEntity(Base):
        __tablename__ = "crm_work_tasks"

        id: Mapped[str] = mapped_column(String(80), primary_key=True)
        entity_id: Mapped[str] = mapped_column(String(80), index=True)
        status: Mapped[str] = mapped_column(String(32), index=True)
        body: Mapped[dict] = mapped_column(JSON)
        updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    class StoreAuxRow(Base):
        __tablename__ = "crm_store_aux"

        key: Mapped[str] = mapped_column(String(64), primary_key=True)
        payload: Mapped[dict] = mapped_column(JSON)
        updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    class StaffRoleRow(Base):
        __tablename__ = "crm_staff_roles"

        telegram_id: Mapped[int] = mapped_column(Integer, primary_key=True)
        role: Mapped[str] = mapped_column(String(32), index=True)
        active: Mapped[bool] = mapped_column(Integer, default=1)
        note: Mapped[str | None] = mapped_column(Text, nullable=True)
        updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    class StaffGrantRow(Base):
        __tablename__ = "crm_staff_grants"

        telegram_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
        role: Mapped[str] = mapped_column(String(32), primary_key=True)
        state: Mapped[str] = mapped_column(String(16), index=True)
        version: Mapped[int] = mapped_column(Integer, default=1)
        issued_by: Mapped[int] = mapped_column(BigInteger)
        note: Mapped[str | None] = mapped_column(Text, nullable=True)
        updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    class StaffInvitationRow(Base):
        __tablename__ = "crm_staff_invitations"

        id: Mapped[str] = mapped_column(String(36), primary_key=True)
        token_hash: Mapped[str] = mapped_column(String(64), unique=True)
        role: Mapped[str] = mapped_column(String(32), index=True)
        name: Mapped[str] = mapped_column(String(120))
        note: Mapped[str | None] = mapped_column(Text, nullable=True)
        bound_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
        claimed_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
        issued_by: Mapped[int] = mapped_column(BigInteger)
        state: Mapped[str] = mapped_column(String(16), index=True)
        version: Mapped[int] = mapped_column(Integer, default=1)
        expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
        updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    class StaffAuditRow(Base):
        __tablename__ = "crm_staff_audit"

        id: Mapped[str] = mapped_column(String(36), primary_key=True)
        actor_id: Mapped[int] = mapped_column(BigInteger)
        subject_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
        role: Mapped[str] = mapped_column(String(32))
        action: Mapped[str] = mapped_column(String(32), index=True)
        reason: Mapped[str] = mapped_column(Text)
        occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    class StaffBootstrapRow(Base):
        __tablename__ = "crm_staff_bootstrap"

        id: Mapped[str] = mapped_column(String(32), primary_key=True)
        owner_id: Mapped[int] = mapped_column(BigInteger)
        created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    class ManagerShiftRow(Base):
        __tablename__ = "crm_manager_shifts"

        id: Mapped[str] = mapped_column(String(36), primary_key=True)
        manager_id: Mapped[int] = mapped_column(BigInteger, index=True)
        starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
        ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
        timezone: Mapped[str] = mapped_column(String(64))
        state: Mapped[str] = mapped_column(String(16), index=True)
        version: Mapped[int] = mapped_column(Integer, default=1)
        created_by: Mapped[int] = mapped_column(BigInteger)
        reason: Mapped[str] = mapped_column(Text)
        updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    class ShiftHandoffRow(Base):
        __tablename__ = "crm_shift_handoffs"

        id: Mapped[str] = mapped_column(String(36), primary_key=True)
        from_manager_id: Mapped[int] = mapped_column(BigInteger, index=True)
        to_manager_id: Mapped[int] = mapped_column(BigInteger, index=True)
        state: Mapped[str] = mapped_column(String(16), index=True)
        reason: Mapped[str] = mapped_column(Text)
        version: Mapped[int] = mapped_column(Integer, default=1)
        created_by: Mapped[int] = mapped_column(BigInteger)
        created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
        updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
        accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    class ShiftHandoffItemRow(Base):
        __tablename__ = "crm_shift_handoff_items"

        id: Mapped[str] = mapped_column(String(36), primary_key=True)
        handoff_id: Mapped[str] = mapped_column(String(36), index=True)
        application_id: Mapped[str] = mapped_column(String(80), index=True)
        order_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
        snapshot_status: Mapped[str] = mapped_column(String(32))
        open_tasks: Mapped[int] = mapped_column(Integer, default=0)
        accepted: Mapped[bool] = mapped_column(Boolean, default=False)

    class CommandJournalRow(Base):
        __tablename__ = "crm_command_journal"

        idempotency_key: Mapped[str] = mapped_column(String(100), primary_key=True)
        application_id: Mapped[str] = mapped_column(String(80), index=True)
        manager_id: Mapped[int] = mapped_column(Integer)
        fingerprint: Mapped[str] = mapped_column(String(64))
        command: Mapped[str] = mapped_column(String(80))
        status: Mapped[str] = mapped_column(String(16), index=True)
        error: Mapped[str | None] = mapped_column(Text, nullable=True)
        created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
        updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    class OwnerAnalyticsEventRow(Base):
        """Append-only product/domain telemetry, separate from the CRM snapshot.

        ISO-8601 strings are deliberate: they sort identically in PostgreSQL and
        SQLite (the supported local test backend) and keep the event contract
        independent of a database session timezone.
        """

        __tablename__ = "owner_analytics_events"

        event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
        event_name: Mapped[str] = mapped_column(String(64), index=True)
        schema_version: Mapped[int] = mapped_column(Integer, default=1)
        occurred_at: Mapped[str] = mapped_column(String(40), index=True)
        received_at: Mapped[str] = mapped_column(String(40))
        origin: Mapped[str] = mapped_column(String(16), index=True)
        visitor_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
        session_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
        attempt_id: Mapped[str | None] = mapped_column(String(80), index=True, nullable=True)
        request_key: Mapped[str | None] = mapped_column(String(80), index=True, nullable=True)
        root_order_id: Mapped[str | None] = mapped_column(String(80), index=True, nullable=True)
        stage_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
        campaign_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
        link_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
        click_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
        surface: Mapped[str | None] = mapped_column(String(40), nullable=True)
        screen_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
        action_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
        ui_version: Mapped[str | None] = mapped_column(String(40), index=True, nullable=True)
        result: Mapped[str | None] = mapped_column(String(30), nullable=True)
        actor_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
        amount_kopecks: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
        is_test: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
        external_id: Mapped[str | None] = mapped_column(String(100), index=True, nullable=True)
        properties: Mapped[dict] = mapped_column(JSON, default=dict)

    class OwnerAnalyticsDailyRow(Base):
        """Long-term daily aggregate retained after raw telemetry expires."""

        __tablename__ = "owner_analytics_daily"
        __table_args__ = (
            Index("ix_owner_analytics_daily_scope", "day", "event_name", "origin"),
        )

        day: Mapped[str] = mapped_column(String(10), primary_key=True)
        event_name: Mapped[str] = mapped_column(String(64), primary_key=True)
        origin: Mapped[str] = mapped_column(String(16), primary_key=True)
        campaign_id: Mapped[str] = mapped_column(String(64), primary_key=True, default="")
        ui_version: Mapped[str] = mapped_column(String(40), primary_key=True, default="")
        event_count: Mapped[int] = mapped_column(BigInteger, default=0)
        visitor_count: Mapped[int] = mapped_column(BigInteger, default=0)
        generated_at: Mapped[str] = mapped_column(String(40))

else:  # pragma: no cover

    class Base:
        metadata = None

    OutboxRow = CommandJournalRow = StoreSnapshotRow = StaffRoleRow = None  # type: ignore
    StaffGrantRow = StaffInvitationRow = StaffAuditRow = StaffBootstrapRow = None  # type: ignore
    ManagerShiftRow = None  # type: ignore
    ShiftHandoffRow = ShiftHandoffItemRow = None  # type: ignore
    ApplicationEntity = OrderEntity = WorkTaskEntity = StoreAuxRow = None  # type: ignore
    OwnerAnalyticsEventRow = OwnerAnalyticsDailyRow = None  # type: ignore


_engine = None
_Session: sessionmaker[Session] | None = None


def crm_pg_enabled() -> bool:
    if not (settings.crm_database_url or "").strip():
        return False
    if create_engine is None:
        log.error("CRM_DATABASE_URL is set but sqlalchemy/psycopg are not installed")
        return False
    return True


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_analytics_columns(engine) -> None:
    """Idempotently upgrade an existing append-only analytics table.

    SQLAlchemy ``create_all`` never alters an existing table. PostgreSQL and
    SQLite both support ``ADD COLUMN``, so the additive migration is safe for
    the local test backend and production without rewriting event history.
    """
    if inspect is None or text is None:
        return
    inspector = inspect(engine)
    if not inspector.has_table("owner_analytics_events"):
        return
    existing = {column["name"] for column in inspector.get_columns("owner_analytics_events")}
    additions = {
        "root_order_id": "VARCHAR(80)",
        "stage_id": "VARCHAR(80)",
    }
    missing = {name: ddl for name, ddl in additions.items() if name not in existing}
    if not missing:
        return
    with engine.begin() as connection:
        for name, ddl in missing.items():
            connection.execute(text(f"ALTER TABLE owner_analytics_events ADD COLUMN {name} {ddl}"))


def _ensure_notification_columns(engine) -> None:
    """Additive upgrade of durable notification jobs for access metadata, DLQ and cancellation."""
    if inspect is None or text is None:
        return
    inspector = inspect(engine)
    if not inspector.has_table("crm_notification_jobs"):
        return
    existing = {column["name"] for column in inspector.get_columns("crm_notification_jobs")}
    additions = {
        "application_id": "VARCHAR(160)",
        "order_id": "VARCHAR(160)",
        "recipient_id": "BIGINT",
        "required_role": "VARCHAR(32)",
        "assignment_version": "INTEGER",
        "sensitive": "BOOLEAN DEFAULT FALSE",
        "error_code": "VARCHAR(64)",
        "cancelled_at": "TIMESTAMP WITH TIME ZONE" if engine.dialect.name == "postgresql" else "DATETIME",
        "dead_lettered_at": "TIMESTAMP WITH TIME ZONE" if engine.dialect.name == "postgresql" else "DATETIME",
        "outcome_unknown": "BOOLEAN NOT NULL DEFAULT FALSE",
    }
    missing = {name: ddl for name, ddl in additions.items() if name not in existing}
    if missing:
        with engine.begin() as connection:
            for name, ddl in missing.items():
                connection.execute(text(f"ALTER TABLE crm_notification_jobs ADD COLUMN {name} {ddl}"))
    indexes = {
        "ix_crm_notification_jobs_application_id": "application_id",
        "ix_crm_notification_jobs_order_id": "order_id",
        "ix_crm_notification_jobs_recipient_id": "recipient_id",
    }
    with engine.begin() as connection:
        for index_name, column in indexes.items():
            connection.execute(text(
                f"CREATE INDEX IF NOT EXISTS {index_name} ON crm_notification_jobs ({column})"
            ))


def _ensure_service_nonce_composite_key(engine) -> None:
    """Scope nonce uniqueness to the service key.

    The first version of ``crm_service_nonces`` keyed on ``nonce`` alone, so a
    nonce generated by one service blocked the same string from every other
    service. Replay protection must be per service key: the primary key becomes
    ``(kid, nonce)``. Existing tables are upgraded in place (PostgreSQL) or
    rebuilt (SQLite, which cannot drop a primary key constraint).
    """
    if inspect is None or text is None:
        return
    inspector = inspect(engine)
    if not inspector.has_table("crm_service_nonces"):
        return
    pk = inspector.get_pk_constraint("crm_service_nonces")
    columns = list(pk.get("constrained_columns") or [])
    if sorted(columns) == ["kid", "nonce"]:
        return
    if engine.dialect.name == "postgresql":
        with engine.begin() as connection:
            connection.execute(text("SELECT pg_advisory_xact_lock(718420033)"))
            pk_name = pk.get("name") or "crm_service_nonces_pkey"
            connection.execute(text(
                f"ALTER TABLE crm_service_nonces DROP CONSTRAINT IF EXISTS {pk_name}"
            ))
            connection.execute(text(
                "ALTER TABLE crm_service_nonces ADD PRIMARY KEY (kid, nonce)"
            ))
        return
    # SQLite (and other dialects without ALTER TABLE ... DROP CONSTRAINT) rebuild.
    with engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE crm_service_nonces_new ("
            " nonce VARCHAR(64) NOT NULL,"
            " kid VARCHAR(64) NOT NULL,"
            " created_at DATETIME NOT NULL,"
            " PRIMARY KEY (kid, nonce)"
            ")"
        ))
        connection.execute(text(
            "INSERT INTO crm_service_nonces_new (nonce, kid, created_at) "
            "SELECT nonce, kid, created_at FROM crm_service_nonces"
        ))
        connection.execute(text("DROP TABLE crm_service_nonces"))
        connection.execute(text(
            "ALTER TABLE crm_service_nonces_new RENAME TO crm_service_nonces"
        ))
        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_crm_service_nonces_created_at "
            "ON crm_service_nonces (created_at)"
        ))


def init_crm_db() -> None:
    global _engine, _Session
    url = (settings.crm_database_url or "").strip()
    if not url:
        return
    if _engine is not None:
        return
    engine = create_engine(url, pool_pre_ping=True, future=True)
    try:
        from bot import crm_core_models  # noqa: F401
        from bot import crm_service_models  # noqa: F401

        Base.metadata.create_all(engine)
        _ensure_analytics_columns(engine)
        _ensure_notification_columns(engine)
        _ensure_service_nonce_composite_key(engine)
        from bot.crm_ledger_schema import install_ledger_guards

        install_ledger_guards(engine)
    except Exception:
        engine.dispose()
        raise
    _Session = sessionmaker(engine, expire_on_commit=False, future=True)
    _engine = engine
    log.info("CRM PostgreSQL enabled")


def session() -> Session:
    from bot.crm_transactions import BorrowedSession, current_session

    active = current_session()
    if active is not None:
        return BorrowedSession(active)
    if _Session is None:
        raise RuntimeError("CRM database is not configured")
    return _Session()


def independent_session() -> Session:
    """A session that never joins the current CRM transaction.

    Used for records that must survive a rejected request: nonces, audit rows, sessions.
    """
    if _Session is None:
        raise RuntimeError("CRM database is not configured")
    return _Session()


def enqueue_outbox(application_id: str, event: dict) -> None:
    if not crm_pg_enabled():
        return
    init_crm_db()
    now = _utcnow()
    event_id = str(event.get("id") or "")
    if not event_id:
        return
    with session() as db:
        row = db.get(OutboxRow, event_id)
        if row:
            return
        db.add(
            OutboxRow(
                id=event_id,
                application_id=application_id,
                kind=str(event.get("kind") or "text"),
                payload=dict(event),
                status="pending" if event.get("pending", True) else "completed",
                attempts=0,
                created_at=now,
                updated_at=now,
            )
        )
        db.commit()


def mark_outbox(application_id: str, event_id: str, *, status: str, error: str | None = None) -> None:
    if not crm_pg_enabled():
        return
    init_crm_db()
    with session() as db:
        row = db.get(OutboxRow, event_id)
        if not row or row.application_id != application_id:
            return
        row.status = status
        row.updated_at = _utcnow()
        if error:
            row.last_error = error[:2000]
            row.attempts = int(row.attempts or 0) + 1
        db.commit()


def pending_outbox_ids(application_id: str) -> set[str]:
    if not crm_pg_enabled():
        return set()
    init_crm_db()
    with session() as db:
        rows = db.scalars(
            select(OutboxRow.id).where(
                OutboxRow.application_id == application_id,
                OutboxRow.status == "pending",
                OutboxRow.kind != "analytics",
            )
        ).all()
        return set(rows)


def upsert_command_journal(
    *,
    application_id: str,
    idempotency_key: str,
    manager_id: int,
    fingerprint: str,
    command: str,
    status: str,
    error: str | None = None,
) -> None:
    if not crm_pg_enabled():
        return
    init_crm_db()
    now = _utcnow()
    with session() as db:
        row = db.get(CommandJournalRow, idempotency_key)
        if row is None:
            row = CommandJournalRow(
                idempotency_key=idempotency_key,
                application_id=application_id,
                manager_id=manager_id,
                fingerprint=fingerprint,
                command=command,
                status=status,
                error=(error or "")[:2000] or None,
                created_at=now,
                updated_at=now,
            )
            db.add(row)
        else:
            row.status = status
            row.error = (error or "")[:2000] or None
            row.updated_at = now
        db.commit()


def load_command_journal(idempotency_key: str) -> dict | None:
    if not crm_pg_enabled():
        return None
    init_crm_db()
    with session() as db:
        row = db.get(CommandJournalRow, idempotency_key)
        if not row:
            return None
        return {
            "manager_id": row.manager_id,
            "fingerprint": row.fingerprint,
            "status": row.status,
            "error": row.error,
            "command": row.command,
            "application_id": row.application_id,
        }


def reconcile_outbox_from_pg(app) -> None:
    """After restart: ensure memory outbox contains PG-pending events."""
    if not crm_pg_enabled():
        return
    init_crm_db()
    with session() as db:
        rows = db.scalars(
            select(OutboxRow).where(
                OutboxRow.application_id == app.id,
                OutboxRow.status == "pending",
                OutboxRow.kind != "analytics",
            )
        ).all()
        if not rows:
            return
        memory = app.manager_panel.setdefault("outbox", [])
        known = {str(item.get("id")) for item in memory}
        for row in rows:
            if row.id in known:
                continue
            payload = dict(row.payload or {})
            payload.setdefault("id", row.id)
            payload["pending"] = True
            memory.append(payload)
