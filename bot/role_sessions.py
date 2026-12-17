"""Invalidate Mini App authorization and internal sessions when account access changes."""
from datetime import timezone

from sqlalchemy import func, select, update

from bot import crm_db


ACCESS_ACTIONS = ("role_selected", "grant", "revoke", "suspend", "restore")


def invalidate_role_sessions(user_id: int, role: str) -> None:
    if not crm_db.crm_pg_enabled():
        return
    from bot.crm_service_models import ServiceSession
    from bot.staff_access import _audit, _now

    crm_db.init_crm_db()
    with crm_db.session() as db:
        _audit(db, actor=user_id, subject=user_id, role=role,
               action="role_selected", reason="Изменение рабочего режима")
        db.execute(update(ServiceSession).where(
            ServiceSession.telegram_id == user_id, ServiceSession.revoked_at.is_(None),
        ).values(revoked_at=_now()))
        db.commit()


def authorization_is_current(user_id: int, authenticated_at) -> bool:
    if not crm_db.crm_pg_enabled():
        return True
    crm_db.init_crm_db()
    with crm_db.session() as db:
        changed = db.scalar(select(func.max(crm_db.StaffAuditRow.occurred_at)).where(
            crm_db.StaffAuditRow.subject_id == user_id,
            crm_db.StaffAuditRow.action.in_(ACCESS_ACTIONS),
        ))
    if changed is None:
        return True
    if changed.tzinfo is None:
        changed = changed.replace(tzinfo=timezone.utc)
    if authenticated_at.tzinfo is None:
        authenticated_at = authenticated_at.replace(tzinfo=timezone.utc)
    return authenticated_at > changed
