from __future__ import annotations

from datetime import datetime, timezone

from app.models import FileJob


def lease_valid(job: FileJob, owner: str, fencing_token: int) -> bool:
    now = datetime.now(timezone.utc)
    if job.lease_owner != owner:
        return False
    if job.fencing_token != fencing_token:
        return False
    if job.lease_until and job.lease_until < now:
        return False
    return True