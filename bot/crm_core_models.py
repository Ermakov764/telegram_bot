"""Persistent CRM revisions, stage records, conversations and financial journal."""
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from bot.crm_db import Base


class CRMRevision(Base):
    __tablename__ = "crm_core_revision"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    version: Mapped[int] = mapped_column(BigInteger, default=1)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source_digest: Mapped[str] = mapped_column(String(64))


class StageRecord(Base):
    __tablename__ = "crm_stage_records"

    application_id: Mapped[str] = mapped_column(ForeignKey("crm_applications.id"), primary_key=True)
    collection: Mapped[str] = mapped_column(String(32), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, primary_key=True)
    status: Mapped[str] = mapped_column(String(32), index=True)
    body: Mapped[dict] = mapped_column(JSON)


class ConversationRecord(Base):
    __tablename__ = "crm_conversation_records"

    collection: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope: Mapped[str] = mapped_column(String(80), primary_key=True)
    message_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    position: Mapped[int] = mapped_column(Integer)
    body: Mapped[dict] = mapped_column(JSON)


class FinancialOperation(Base):
    __tablename__ = "crm_financial_operations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    source_key: Mapped[str] = mapped_column(String(160), unique=True)
    operation_type: Mapped[str] = mapped_column(String(40), index=True)
    party_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    application_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    occurred_at: Mapped[str] = mapped_column(String(40), index=True)
    body: Mapped[dict] = mapped_column(JSON)


class FinancialPosting(Base):
    __tablename__ = "crm_financial_postings"
    __table_args__ = (
        CheckConstraint("amount_kopecks > 0", name="ck_crm_posting_positive"),
        CheckConstraint("side IN ('debit', 'credit')", name="ck_crm_posting_side"),
    )

    operation_id: Mapped[str] = mapped_column(ForeignKey("crm_financial_operations.id"), primary_key=True)
    side: Mapped[str] = mapped_column(String(6), primary_key=True)
    account: Mapped[str] = mapped_column(String(40), index=True)
    amount_kopecks: Mapped[int] = mapped_column(BigInteger)


class ApiReplayRow(Base):
    __tablename__ = "crm_api_replays"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    response: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FinancialSource(Base):
    __tablename__ = "crm_financial_sources"

    id: Mapped[str] = mapped_column(String(160), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    body: Mapped[dict] = mapped_column(JSON)


class NotificationJob(Base):
    __tablename__ = "crm_notification_jobs"
    __table_args__ = (Index("ix_notification_jobs_due", "status", "available_at"),)

    id: Mapped[str] = mapped_column(String(160), primary_key=True)
    payload: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[str | None] = mapped_column(String(32), nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    message_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    application_id: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    order_id: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    recipient_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    required_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    assignment_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sensitive: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=False)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dead_lettered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    outcome_unknown: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    """Попытка могла дойти до Telegram, но подтверждения нет (истёкшая аренда или таймаут)."""


class NotificationDependency(Base):
    __tablename__ = "crm_notification_dependencies"

    job_id: Mapped[str] = mapped_column(ForeignKey("crm_notification_jobs.id"), primary_key=True)
    previous_job_id: Mapped[str] = mapped_column(ForeignKey("crm_notification_jobs.id"), index=True)
