"""Durable Telegram attachment archive, committed with the source CRM records."""
from datetime import datetime, timedelta, timezone
import hashlib
from uuid import uuid4

from sqlalchemy import DateTime, Integer, String, Text, event, func, select, update
from sqlalchemy.orm import Mapped, mapped_column

from bot import crm_db
from bot.config import settings
from bot.crm_core_models import ConversationRecord, StageRecord


class ArchivedTelegramFile(crm_db.Base):
    __tablename__ = "crm_telegram_file_archive"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    file_id: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(String(512))
    status: Mapped[str] = mapped_column(String(16), index=True, default="pending")
    version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    lease_token: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(100), nullable=True)


SOURCES = (
    (crm_db.ApplicationEntity, "body"), (crm_db.OrderEntity, "body"),
    (crm_db.WorkTaskEntity, "body"), (crm_db.StoreAuxRow, "payload"),
    (ConversationRecord, "body"), (StageRecord, "body"),
)


def archive_id(file_id):
    bot_id = settings.bot_token.split(":", 1)[0]
    return hashlib.sha256(f"{bot_id}:{file_id}".encode()).hexdigest()


def attachment_refs(value):
    if isinstance(value, dict):
        file_id = value.get("file_id")
        if isinstance(file_id, str) and file_id and not file_id.startswith("ufs:"):
            yield file_id, str(value.get("name") or value.get("file_name") or "")[:512]
        for child in value.values():
            yield from attachment_refs(child)
    elif isinstance(value, list):
        for child in value:
            yield from attachment_refs(child)


def enqueue(db, value):
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert

    insert = pg_insert if db.bind.dialect.name == "postgresql" else sqlite_insert
    refs = dict(attachment_refs(value))
    # Stable order prevents competing transactions locking the same files in opposite orders.
    for file_id, name in sorted(refs.items()):
        db.execute(insert(ArchivedTelegramFile).values(
            id=archive_id(file_id), file_id=file_id, name=name, status="pending",
            attempts=0, available_at=datetime.now(timezone.utc),
        ).on_conflict_do_nothing(index_elements=["id"]))


def capture_attachments(db, flush_context, instances):
    if not settings.ufs_enabled:
        return
    payloads = []
    for row in list(db.new) + list(db.dirty):
        for model, column in SOURCES:
            if isinstance(row, model):
                payloads.append(getattr(row, column))
                break
    enqueue(db, payloads)


def register_capture(factory):
    event.listen(factory, "before_flush", capture_attachments)


def backfill():
    """Stream existing records without rewriting their business state."""
    for model, column in SOURCES:
        with crm_db.independent_session() as source:
            rows = source.execute(select(getattr(model, column)).execution_options(yield_per=100))
            for batch in rows.partitions(100):
                with crm_db.independent_session() as target, target.begin():
                    for (body,) in batch:
                        enqueue(target, body)


def claim():
    now = datetime.now(timezone.utc)
    with crm_db.independent_session() as db, db.begin():
        row = db.scalar(select(ArchivedTelegramFile).where(
            ArchivedTelegramFile.status.in_(["pending", "processing"]),
            ArchivedTelegramFile.available_at <= now,
        ).order_by(ArchivedTelegramFile.available_at, ArchivedTelegramFile.id)
            .limit(1).with_for_update(skip_locked=True))
        if row is None:
            return None
        row.status = "processing"
        row.lease_token = uuid4().hex
        row.available_at = now + timedelta(minutes=10)
        row.attempts += 1
        return {key: getattr(row, key) for key in ("id", "file_id", "name", "lease_token", "attempts")}


def finish(job, *, version_id=None, error=None):
    values = {"lease_token": None, "last_error": error}
    if version_id:
        values.update(status="ready", version_id=version_id)
    else:
        values.update(status="pending", available_at=datetime.now(timezone.utc) + timedelta(
            seconds=min(3600, 30 * 2 ** min(job["attempts"], 7))))
    with crm_db.independent_session() as db, db.begin():
        db.execute(update(ArchivedTelegramFile).where(
            ArchivedTelegramFile.id == job["id"],
            ArchivedTelegramFile.lease_token == job["lease_token"],
        ).values(**values))


def archived_reference(file_id):
    if not settings.ufs_enabled or not crm_db.crm_pg_enabled():
        return None
    with crm_db.independent_session() as db:
        row = db.get(ArchivedTelegramFile, archive_id(file_id))
        if row and row.status == "ready":
            return row.version_id, row.id, row.name
    return None


def archive_status():
    with crm_db.independent_session() as db:
        counts = dict(db.execute(select(
            ArchivedTelegramFile.status, func.count(),
        ).group_by(ArchivedTelegramFile.status)).all())
        failures = db.scalar(select(func.count()).select_from(ArchivedTelegramFile).where(
            ArchivedTelegramFile.status != "ready", ArchivedTelegramFile.last_error.is_not(None),
        ))
    return {"ready": counts.get("ready", 0), "pending": counts.get("pending", 0),
            "processing": counts.get("processing", 0), "retrying": failures}
