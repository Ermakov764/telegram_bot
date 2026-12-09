from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.config import settings
from app.errors import UfsError
from app.models import ScopeQuota


def reserve_scope_quota(db: Session, scope_id: str, nbytes: int) -> None:
    row = db.get(ScopeQuota, scope_id) or ScopeQuota(scope_id=scope_id)
    if row.scope_id not in {r.scope_id for r in db.query(ScopeQuota).filter(ScopeQuota.scope_id == scope_id)}:
        db.add(row)
        db.flush()
    projected = row.used_bytes + row.reserved_bytes + nbytes
    if projected > settings.scope_quota_bytes:
        raise UfsError("QUOTA_EXCEEDED", "Превышена квота файлового пространства", status=413)
    row.reserved_bytes += nbytes
    db.add(row)


def commit_scope_quota(db: Session, scope_id: str, nbytes: int) -> None:
    row = db.get(ScopeQuota, scope_id)
    if not row:
        return
    row.reserved_bytes = max(0, row.reserved_bytes - nbytes)
    row.used_bytes += nbytes
    db.add(row)


def release_scope_quota(db: Session, scope_id: str, nbytes: int) -> None:
    row = db.get(ScopeQuota, scope_id)
    if not row:
        return
    row.reserved_bytes = max(0, row.reserved_bytes - nbytes)
    db.add(row)


def assert_upload_size(nbytes: int) -> None:
    if nbytes <= 0 or nbytes > settings.file_max_bytes:
        raise UfsError("QUOTA_EXCEEDED", "Размер файла вне допустимого диапазона", status=413)


def upload_not_expired(expires_at: datetime) -> None:
    if expires_at <= datetime.now(timezone.utc):
        raise UfsError("UPLOAD_EXPIRED", "Сессия загрузки истекла", status=409, retryable=False)