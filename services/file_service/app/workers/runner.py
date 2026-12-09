from __future__ import annotations

import logging
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.config import settings
from app.db import db_session
from app.domain import (
    run_archive_extract_job,
    run_diff_job,
    run_maintenance_job,
    run_ocr_job,
    run_preview_job,
    run_watermark_job,
    run_zip_job,
)
from app.models import FileJob
from app.workers.leases import lease_valid

log = logging.getLogger(__name__)


def _claim_job(db) -> tuple[FileJob | None, str | None, int | None]:
    now = datetime.now(timezone.utc)
    job = db.scalars(
        select(FileJob)
        .where(FileJob.state == "queued", FileJob.next_run_at <= now)
        .order_by(FileJob.priority.asc(), FileJob.next_run_at.asc())
        .with_for_update(skip_locked=True)
        .limit(1)
    ).first()
    if not job:
        return None, None, None
    owner = threading.current_thread().name
    job.state = "processing"
    job.attempts += 1
    job.lease_owner = owner
    job.lease_until = now + timedelta(seconds=settings.job_timeout_sec)
    job.fencing_token += 1
    token = job.fencing_token
    db.add(job)
    db.flush()
    return job, owner, token


def _execute(job_id: uuid.UUID, owner: str, token: int) -> None:
    db = db_session()
    try:
        job = db.get(FileJob, job_id)
        if not job or not lease_valid(job, owner, token):
            db.rollback()
            return
        try:
            if job.kind == "preview":
                run_preview_job(db, job)
            elif job.kind == "diff":
                run_diff_job(db, job)
            elif job.kind == "ocr":
                run_ocr_job(db, job)
            elif job.kind == "manifest_zip":
                run_zip_job(db, job)
            elif job.kind == "maintenance":
                run_maintenance_job(db, job)
            elif job.kind == "watermark":
                run_watermark_job(db, job)
            elif job.kind == "archive_extract":
                run_archive_extract_job(db, job)
            else:
                job.state = "completed"
                db.add(job)
            if not lease_valid(db.get(FileJob, job_id), owner, token):
                db.rollback()
                return
            db.commit()
        except Exception as exc:
            db.rollback()
            db = db_session()
            job = db.get(FileJob, job_id)
            if job and lease_valid(job, owner, token):
                job.state = "failed" if job.attempts >= job.max_attempts else "queued"
                job.last_error = str(exc)[:500]
                job.next_run_at = datetime.now(timezone.utc) + timedelta(seconds=min(60, job.attempts * 5))
                db.add(job)
                db.commit()
            log.exception("UFS job %s failed", job_id)
    finally:
        db.close()


def process_jobs_once() -> bool:
    db = db_session()
    try:
        job, owner, token = _claim_job(db)
        if not job:
            db.rollback()
            return False
        job_id = job.id
        db.commit()
    finally:
        db.close()
    _execute(job_id, owner or "", token or 0)
    return True


def worker_loop(stop_event: threading.Event) -> None:
    log.info("UFS worker started")
    while not stop_event.is_set():
        worked = process_jobs_once()
        if not worked:
            stop_event.wait(settings.worker_poll_sec)


def start_worker_background() -> threading.Event:
    stop = threading.Event()
    if settings.run_worker:
        thread = threading.Thread(target=worker_loop, args=(stop,), name="ufs-worker", daemon=True)
        thread.start()
    return stop