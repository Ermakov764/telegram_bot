"""Queue helpers shared by upload, preview and administrative jobs."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import FileJob


def enqueue_job(db: Session, *, kind: str, dedup_key: str, payload: dict, priority: int = 100) -> FileJob:
    existing = db.scalars(select(FileJob).where(FileJob.dedup_key == dedup_key)).first()
    if existing:
        return existing
    job = FileJob(dedup_key=dedup_key, kind=kind, payload_json=payload, priority=priority)
    db.add(job)
    db.flush()
    return job
