from __future__ import annotations

from prometheus_client import CollectorRegistry, Gauge, generate_latest

from app import domain
from sqlalchemy.orm import Session

_registry = CollectorRegistry()
_jobs_queued = Gauge("ufs_jobs_queued", "Queued file jobs", registry=_registry)
_jobs_processing = Gauge("ufs_jobs_processing", "Processing file jobs", registry=_registry)
_jobs_failed = Gauge("ufs_jobs_failed", "Failed file jobs", registry=_registry)
_storage_used = Gauge("ufs_storage_used_bytes", "Committed bytes per scopes", registry=_registry)
_storage_reserved = Gauge("ufs_storage_reserved_bytes", "Reserved upload bytes", registry=_registry)


def render_metrics(db: Session) -> bytes:
    stats = domain.admin_metrics(db)
    jobs = stats.get("jobs") or {}
    storage = stats.get("storage") or {}
    _jobs_queued.set(int(jobs.get("queued") or 0))
    _jobs_processing.set(int(jobs.get("processing") or 0))
    _jobs_failed.set(int(jobs.get("failed") or 0))
    _storage_used.set(int(storage.get("used_bytes") or 0))
    _storage_reserved.set(int(storage.get("reserved_bytes") or 0))
    return generate_latest(_registry)