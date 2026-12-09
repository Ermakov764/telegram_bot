"""Central staff roles (Wave C): optional PostgreSQL with env fallback."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from bot.config import settings

log = logging.getLogger(__name__)

_CACHE: dict[str, set[int]] | None = None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def staff_from_db_enabled() -> bool:
    return bool(settings.crm_staff_from_db)


def staff_ids_for_role(role: str) -> set[int]:
    if not staff_from_db_enabled():
        return set()
    global _CACHE
    if _CACHE is None:
        _CACHE = _load_all_roles()
    return set(_CACHE.get(role) or ())


def invalidate_staff_cache() -> None:
    global _CACHE
    _CACHE = None


def _load_all_roles() -> dict[str, set[int]]:
    from bot import crm_db

    if not crm_db.crm_pg_enabled() or crm_db.StaffRoleRow is None:
        return {}
    try:
        crm_db.init_crm_db()
        out: dict[str, set[int]] = {}
        with crm_db.session() as db:
            rows = db.scalars(crm_db.select(crm_db.StaffRoleRow).where(crm_db.StaffRoleRow.active == 1)).all()
            for row in rows:
                out.setdefault(str(row.role), set()).add(int(row.telegram_id))
        return out
    except Exception:
        log.exception("staff_registry load failed")
        return {}


def upsert_staff_role(*, telegram_id: int, role: str, active: bool = True, note: str = "") -> None:
    from bot import crm_db

    if not crm_db.crm_pg_enabled() or crm_db.StaffRoleRow is None:
        raise RuntimeError("CRM_DATABASE_URL required for staff registry")
    crm_db.init_crm_db()
    now = _utcnow()
    with crm_db.session() as db:
        row = db.get(crm_db.StaffRoleRow, telegram_id)
        if row is None:
            db.add(
                crm_db.StaffRoleRow(
                    telegram_id=telegram_id,
                    role=role,
                    active=1 if active else 0,
                    note=note[:500] or None,
                    updated_at=now,
                )
            )
        else:
            row.role = role
            row.active = 1 if active else 0
            row.note = note[:500] or None
            row.updated_at = now
        db.commit()
    invalidate_staff_cache()