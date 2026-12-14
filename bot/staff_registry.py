"""Central staff roles (Wave C): optional PostgreSQL with env fallback."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from bot.config import settings

log = logging.getLogger(__name__)

def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def staff_from_db_enabled() -> bool:
    return bool(settings.crm_staff_from_db)


def staff_ids_for_role(role: str) -> set[int]:
    if not staff_from_db_enabled() and role != "superuser":
        return set()
    return set(_load_all_roles().get(role) or ())


def all_staff_ids() -> set[int]:
    """One-query union for analytics/test exclusion checks."""
    return {
        telegram_id
        for ids in _load_all_roles().values()
        for telegram_id in ids
    }


def invalidate_staff_cache() -> None:
    """Compatibility hook for callers after a role update."""


def _load_all_roles() -> dict[str, set[int]]:
    from bot import crm_db

    if not crm_db.crm_pg_enabled() or crm_db.StaffGrantRow is None:
        return {}
    try:
        crm_db.init_crm_db()
        out: dict[str, set[int]] = {}
        with crm_db.session() as db:
            grants = db.scalars(crm_db.select(crm_db.StaffGrantRow)).all()
            managed_roles = {(int(row.telegram_id), str(row.role)) for row in grants}
            legacy = db.scalars(crm_db.select(crm_db.StaffRoleRow).where(crm_db.StaffRoleRow.active == 1)).all()
            for row in legacy:
                if row.role == "superuser":
                    continue
                if (int(row.telegram_id), str(row.role)) not in managed_roles:
                    out.setdefault(str(row.role), set()).add(int(row.telegram_id))
            for row in grants:
                if row.state != "active":
                    continue
                out.setdefault(str(row.role), set()).add(int(row.telegram_id))
        return out
    except Exception:
        log.exception("staff_registry load failed")
        return {}


def lock_staff_account(db, telegram_id: int) -> None:
    """Serialize role changes even when this account has no grant row yet."""
    from sqlalchemy import text

    if db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:telegram_id)"), {"telegram_id": telegram_id})


def upsert_staff_role(*, telegram_id: int, role: str, active: bool = True, note: str = "") -> None:
    if role not in {"manager", "executor", "administrator", "ufs_admin"}:
        raise ValueError("unsupported staff role")
    from bot import crm_db

    if not crm_db.crm_pg_enabled() or crm_db.StaffGrantRow is None:
        raise RuntimeError("CRM_DATABASE_URL required for staff registry")
    crm_db.init_crm_db()
    now = _utcnow()
    with crm_db.session() as db:
        lock_staff_account(db, telegram_id)
        if active and role != "ufs_admin":
            conflicting = db.scalars(crm_db.select(crm_db.StaffGrantRow).where(
                crm_db.StaffGrantRow.telegram_id == telegram_id,
                crm_db.StaffGrantRow.state == "active",
            )).all()
            if any(grant.role not in {role, "ufs_admin"} for grant in conflicting):
                raise ValueError("employee already has another staff role")
            legacy = db.get(crm_db.StaffRoleRow, telegram_id)
            if legacy and legacy.active and legacy.role not in {role, "ufs_admin"}:
                raise ValueError("employee has a conflicting legacy role")
        row = db.get(crm_db.StaffGrantRow, (telegram_id, role))
        if row is None:
            db.add(
                crm_db.StaffGrantRow(
                    telegram_id=telegram_id,
                    role=role,
                    state="active" if active else "revoked",
                    version=1,
                    issued_by=0,
                    note=note[:500] or None,
                    updated_at=now,
                )
            )
        else:
            row.state = "active" if active else "revoked"
            row.version += 1
            row.note = note[:500] or None
            row.updated_at = now
        db.commit()
    invalidate_staff_cache()


def filter_revoked_ids(candidates: set[int], role: str) -> set[int]:
    """Explicit database revocation overrides legacy environment allowlists."""
    from bot import crm_db

    if not candidates or not crm_db.crm_pg_enabled():
        return candidates
    crm_db.init_crm_db()
    with crm_db.session() as db:
        revoked = db.scalars(crm_db.select(crm_db.StaffGrantRow.telegram_id).where(
            crm_db.StaffGrantRow.role == role,
            crm_db.StaffGrantRow.state != "active",
            crm_db.StaffGrantRow.telegram_id.in_(candidates),
        )).all()
        return candidates - set(revoked)
