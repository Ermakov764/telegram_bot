"""Persistent CRM revisions, stage records, conversations and financial journal."""
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Integer, JSON, String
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
