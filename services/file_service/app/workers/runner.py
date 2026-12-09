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


def _extend_lease(job_id: uuid.UUID, owner: str, token: int) -> None:
    db = db_session()
    try:
        job = db.get(FileJob, job_id)
        if job and lease_valid(job, owner, token):
            job.lease_until = datetime.now(timezone.utc) + timedelta(seconds=settings.job_timeout_sec)
            db.add(job)
            db.commit()
    finally:
        db.close()

log = logging.getLogger(__name__)
WORKER_ID = str(uuid.uuid4())


def recover_stale_jobs(db) -> None:
    now = datetime.now(timezone.utc)
    stale = db.scalars(
        select(FileJob).where(
            FileJob.state == "processing",
            FileJob.lease_until.is_not(None),
            FileJob.lease_until < now,
        )
    ).all()
    for job in stale:
        if job.attempts >= job.max_attempts:
            job.state = "failed"
            job.last_error = job.last_error or "lease_expired"
        else:
            job.state = "queued"
            job.last_error = "lease_expired"
            job.next_run_at = now
        job.lease_owner = None
        job.lease_until = None
        db.add(job)


def _claim_job(db) -> tuple[FileJob | None, str | None, int | None]:
    now = datetime.now(timezone.utc)
    recover_stale_jobs(db)
    job = db.scalars(
        select(FileJob)
        .where(FileJob.state == "queued", FileJob.next_run_at <= now)
        .order_by(FileJob.priority.asc(), FileJob.next_run_at.asc())
        .with_for_update(skip_locked=True)
        .limit(1)
    ).first()
    if not job:
        return None, None, None
    job.state = "processing"
    job.attempts += 1
    job.lease_owner = WORKER_ID
    job.lease_until = now + timedelta(seconds=settings.job_timeout_sec)
    job.fencing_token += 1
    token = job.fencing_token
    db.add(job)
    db.flush()
    return job, WORKER_ID, token


def _execute(job_id: uuid.UUID, owner: str, token: int) -> None:
    stop_hb = threading.Event()

    def heartbeat() -> None:
        while not stop_hb.wait(settings.job_heartbeat_sec):
            _extend_lease(job_id, owner, token)

    hb_thread = threading.Thread(target=heartbeat, name="ufs-job-hb", daemon=True)
    hb_thread.start()
    db = db_session()
    try:
        job = db.get(FileJob, job_id)
        if not job or not lease_valid(job, owner, token):
            db.rollback()
            return
        if job.payload_json.get("cancel_requested"):
            job.state = "cancelled"
            job.lease_owner = None
            job.lease_until = None
            db.add(job)
            db.commit()
            return
        try:
            handlers = {
                "preview": run_preview_job,
                "diff": run_diff_job,
                "ocr": run_ocr_job,
                "manifest_zip": run_zip_job,
                "maintenance": run_maintenance_job,
                "watermark": run_watermark_job,
                "archive_extract": run_archive_extract_job,
            }
            handler = handlers.get(job.kind)
            if not handler:
                job.state = "failed"
                job.last_error = f"unknown_kind:{job.kind}"
                db.add(job)
            else:
                handler(db, job)
            refreshed = db.get(FileJob, job_id)
            if not refreshed or not lease_valid(refreshed, owner, token):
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
                job.lease_owner = None
                job.lease_until = None
                db.add(job)
                db.commit()
            log.exception("UFS job %s failed", job_id)
    finally:
        stop_hb.set()
        db.close()


def process_jobs_once() -> bool:
    db = db_session()
    try:
        from app.domain import sweep_expired_upload_sessions

        sweep_expired_upload_sessions(db)
        db.commit()
    except Exception:
        db.rollback()
    finally:
        db.close()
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
    log.info("UFS worker started id=%s", WORKER_ID)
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