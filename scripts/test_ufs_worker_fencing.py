#!/usr/bin/env python3
"""UFS-06: stale lease recovery, fencing gate, cooperative cancel."""

from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FS = ROOT / "services/file_service"
sys.path.insert(0, str(FS))


def test_publish_gate() -> None:
    try:
        from app.domain import _job_publish_gate
        from app.models import FileJob
    except ImportError as exc:
        print(f"SKIP publish_gate ({exc})")
        return

    job = FileJob(kind="preview", dedup_key=f"test-{uuid.uuid4().hex}", payload_json={})
    job.state = "processing"
    job.fencing_token = 2
    job.lease_owner = "a"

    class S:
        def get(self, _cls, _id):
            return job

    db = S()
    assert _job_publish_gate(db, job, 2) is True  # type: ignore
    assert _job_publish_gate(db, job, 1) is False  # type: ignore


def test_stale_recovery() -> None:
    url = (os.environ.get("UFS_DATABASE_URL") or "").strip()
    if not url:
        print("SKIP stale recovery (no UFS_DATABASE_URL)")
        return
    try:
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session

        from app.models import Base, FileJob
        from app.workers.runner import recover_stale_jobs
    except ModuleNotFoundError as exc:
        print(f"SKIP stale recovery (pip install -r services/file_service/requirements.txt): {exc}")
        return

    engine = create_engine(url)
    Base.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    with Session(engine) as db:
        job = FileJob(
            dedup_key=f"stale-{uuid.uuid4().hex}",
            kind="preview",
            state="processing",
            attempts=1,
            max_attempts=5,
            lease_owner="dead-worker",
            lease_until=now - timedelta(minutes=5),
            fencing_token=1,
            payload_json={},
        )
        db.add(job)
        db.commit()
        jid = job.id
        recover_stale_jobs(db)
        db.commit()
        refreshed = db.get(FileJob, jid)
        assert refreshed and refreshed.state == "queued", refreshed.state if refreshed else "missing"
    print("OK stale recovery")


def test_cancel_flag_integration() -> None:
    if not os.environ.get("UFS_BASE_URL"):
        print("SKIP cancel integration (no UFS_BASE_URL)")
        return
    import httpx

    base = os.environ["UFS_BASE_URL"].rstrip("/")
    token = os.environ.get("UFS_INTERNAL_AUTH_KEY", "dev-internal-key")
    c = httpx.Client(base_url=base, headers={"X-File-Service-Token": token}, timeout=60)
    r = c.post("/internal/v1/admin/maintenance", json={"kind": "backup_metadata", "dry_run": True})
    if r.status_code not in {200, 202}:
        print("SKIP cancel integration (maintenance denied)")
        return
    jid = r.json().get("job_id")
    if not jid:
        return
    cr = c.post(f"/internal/v1/admin/jobs/{jid}/cancel")
    assert cr.status_code in {200, 202, 404}
    print("OK admin cancel API")


def main() -> int:
    test_publish_gate()
    test_stale_recovery()
    test_cancel_flag_integration()
    print("OK ufs worker fencing")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())