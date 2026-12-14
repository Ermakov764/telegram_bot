"""Access and assignment checks for durable notifications.

A queued Telegram message is an intent, not an authority. The worker checks the
linked CRM entity, current assignee and staff grant immediately before every
network send, and business operations cancel stale pending jobs in the same
transaction that revokes access or reassigns work.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import and_, or_, select, update

from bot import crm_db
from bot.crm_core_models import NotificationJob

ACTIVE_JOB_STATUSES = ("pending", "sending")
TERMINAL_ENTITY_STATUSES = frozenset({"closed", "cancelled"})


@dataclass(frozen=True)
class JobAccess:
    application_id: str | None = None
    order_id: str | None = None
    recipient_id: int | None = None
    required_role: str | None = None
    assignment_version: int | None = None
    sensitive: bool = False

    @property
    def needs_check(self) -> bool:
        return bool(self.required_role or self.application_id or self.order_id or self.sensitive)


def _as_int(value) -> int | None:
    try:
        if value is None or value == "":
            return None
        return int(value)
    except (TypeError, ValueError):
        return None


def _grant_row(db, telegram_id: int, role: str):
    grant_cls = getattr(crm_db, "StaffGrantRow", None)
    if grant_cls is None:
        return None
    return db.get(grant_cls, (int(telegram_id), role))


def _legacy_role_row(db, telegram_id: int):
    role_cls = getattr(crm_db, "StaffRoleRow", None)
    if role_cls is None:
        return None
    return db.get(role_cls, int(telegram_id))


def recipient_has_role(db, recipient_id: int, role: str) -> bool:
    """Mirror ``settings`` + ``staff_registry`` revocation semantics on ``db``."""
    from bot.config import settings

    role = (role or "").strip().lower()
    employee_id = _as_int(recipient_id)
    if employee_id is None:
        return False
    if not role:
        return True

    grant = _grant_row(db, employee_id, role)
    if grant is not None and str(getattr(grant, "state", "")).lower() != "active":
        return False

    try:
        developers = {int(value) for value in settings.developer_ids()}
    except Exception:
        developers = set()
    if employee_id in developers:
        return True

    if not settings.crm_staff_from_db:
        raw = {
            "manager": settings.manager_telegram_ids,
            "executor": settings.executor_telegram_ids,
            "administrator": settings.admin_telegram_ids,
            "superuser": settings.superuser_telegram_id,
        }.get(role, "")
        try:
            configured = {int(value.strip()) for value in str(raw).split(",") if value.strip()}
        except ValueError:
            configured = set()
        if employee_id in configured:
            return True
        return bool(grant is not None)

    if grant is not None:
        return True
    legacy = _legacy_role_row(db, employee_id)
    if legacy is None or not bool(getattr(legacy, "active", 0)):
        return False
    return str(getattr(legacy, "role", "")).lower() == role


def _app_body(db, application_id: str | None) -> tuple[object | None, dict | None]:
    app_cls = getattr(crm_db, "ApplicationEntity", None)
    if app_cls is None or not application_id:
        return None, None
    row = db.get(app_cls, str(application_id))
    if row is None:
        return None, None
    return row, dict(getattr(row, "body", None) or {})


def _order_row(db, order_id: str | None, application_id: str | None) -> tuple[object | None, dict | None]:
    order_cls = getattr(crm_db, "OrderEntity", None)
    if order_cls is None:
        return None, None
    row = None
    if order_id:
        row = db.get(order_cls, str(order_id))
    if row is None and application_id:
        row = db.scalar(select(order_cls).where(
            order_cls.application_id == str(application_id),
        ).order_by(order_cls.updated_at.desc()).limit(1))
    if row is None:
        return None, None
    return row, dict(getattr(row, "body", None) or {})

def _current_manager_owner(db, application_id: str | None, app_body: dict | None) -> int | None:
    if app_body:
        panel = app_body.get("manager_panel") or {}
        owner = _as_int(panel.get("owner_id") if isinstance(panel, dict) else None)
        if owner is not None:
            return owner
        owner = _as_int(app_body.get("manager_telegram_id"))
        if owner is not None:
            return owner
    task_cls = getattr(crm_db, "WorkTaskEntity", None)
    if task_cls is None or not application_id:
        return None
    rows = db.scalars(select(task_cls).where(
        task_cls.entity_id == str(application_id),
        task_cls.status.in_(["queued", "claimed"]),
    )).all()
    owners = {
        _as_int((getattr(row, "body", None) or {}).get("claimed_by"))
        for row in rows
    }
    owners.discard(None)
    if len(owners) == 1:
        return next(iter(owners))
    return None


def validate_job_access(db, access: JobAccess) -> tuple[bool, str]:
    """Return ``(allowed, reason_code)`` for a job about to be sent."""
    if not access.needs_check:
        return True, ""
    recipient = _as_int(access.recipient_id)

    if access.required_role and (
        recipient is None or not recipient_has_role(db, recipient, access.required_role)
    ):
        return False, "access_revoked"

    app_row = None
    app_body = None
    if access.application_id:
        app_row, app_body = _app_body(db, access.application_id)
        if app_row is None and access.order_id is None:
            return False, "entity_missing"

    order_row = None
    order_body = None
    if access.order_id:
        order_row, order_body = _order_row(db, access.order_id, access.application_id)
        if order_row is None:
            return False, "entity_missing"
    elif access.application_id:
        order_row, order_body = _order_row(db, None, access.application_id)

    if access.application_id and app_row is None and order_row is None:
        return False, "entity_missing"
    if (
        app_row is not None
        and str(getattr(app_row, "status", "") or "").lower() in TERMINAL_ENTITY_STATUSES
        and access.required_role in {"manager", "executor"}
        and not access.sensitive
    ):
        return False, "entity_closed"

    role = (access.required_role or "").strip().lower()
    if role == "manager" and recipient is not None:
        if app_body is not None:
            owner = _current_manager_owner(db, access.application_id, app_body)
            if owner is not None and owner != recipient:
                return False, "assignment_changed"
        if order_body is not None:
            order_manager = _as_int(order_body.get("manager_telegram_id"))
            if order_manager is not None and order_manager != recipient:
                return False, "assignment_changed"
    elif role == "executor" and recipient is not None and order_body is not None:
        executor_id = _as_int(order_body.get("executor_telegram_id"))
        if executor_id is not None and executor_id != recipient:
            return False, "assignment_changed"

    if access.assignment_version is not None and order_body is not None:
        current_version = _as_int(order_body.get("assignment_version")) or 0
        if int(access.assignment_version) != current_version:
            return False, "assignment_changed"
    return True, ""


def job_access_from_columns(job) -> JobAccess:
    return JobAccess(
        application_id=getattr(job, "application_id", None),
        order_id=getattr(job, "order_id", None),
        recipient_id=getattr(job, "recipient_id", None),
        required_role=getattr(job, "required_role", None),
        assignment_version=getattr(job, "assignment_version", None),
        sensitive=bool(getattr(job, "sensitive", False)),
    )


def _cancel_query(db, condition, reason: str) -> int:
    now = datetime.now(timezone.utc)
    value = str(reason or "cancelled")[:64]
    result = db.execute(update(NotificationJob).where(
        condition,
        NotificationJob.status.in_(list(ACTIVE_JOB_STATUSES)),
    ).values(
        status="cancelled",
        lease_token=None,
        error_code=value,
        cancelled_at=now,
        last_error=f"cancelled: {value}"[:1000],
    ))
    return int(result.rowcount or 0)


def cancel_jobs_for_recipient(db, telegram_id: int, *, role: str | None = None,
                              reason: str = "access_revoked") -> int:
    conditions = [NotificationJob.recipient_id == int(telegram_id)]
    if role:
        conditions.append(NotificationJob.required_role == role)
    return _cancel_query(db, and_(*conditions), reason)


def cancel_jobs_for_recipient_change(db, *, application_id: str | None, order_id: str | None,
                                     old_recipient: int | None, new_recipient: int | None,
                                     role: str | None = "manager",
                                     reason: str = "assignment_changed") -> int:
    scope = []
    if application_id:
        scope.append(NotificationJob.application_id == str(application_id))
    if order_id:
        scope.append(NotificationJob.order_id == str(order_id))
    if not scope:
        return 0
    conditions = [or_(*scope)]
    if role:
        conditions.append(NotificationJob.required_role == role)
    if new_recipient is not None:
        conditions.append(or_(NotificationJob.recipient_id.is_(None),
                              NotificationJob.recipient_id != int(new_recipient)))
    elif old_recipient is not None:
        conditions.append(NotificationJob.recipient_id == int(old_recipient))
    return _cancel_query(db, and_(*conditions), reason)


def cancel_pending_for_application_assignment(db, application_id: str | None, *,
                                              keep_recipient: int | None = None,
                                              order_id: str | None = None,
                                              role: str | None = "manager",
                                              reason: str = "assignment_changed") -> int:
    if not application_id and not order_id:
        return 0
    return cancel_jobs_for_recipient_change(
        db,
        application_id=application_id,
        order_id=order_id,
        old_recipient=None,
        new_recipient=keep_recipient,
        role=role,
        reason=reason,
    )


def _cancel_with_active_or_new_session(cancel, *, reason: str) -> int:
    from bot.crm_transactions import current_session

    db = current_session()
    if db is not None:
        return cancel(db)
    if not crm_db.crm_pg_enabled():
        return 0
    try:
        crm_db.init_crm_db()
        with crm_db.session() as fresh:
            count = cancel(fresh)
            fresh.commit()
        return count
    except Exception:
        import logging

        logging.getLogger(__name__).exception("Failed to cancel stale notification jobs: %s", reason)
        return 0


def cancel_pending_for_application(*, application_id: str | None = None,
                                   order_id: str | None = None,
                                   keep_recipient: int | None = None,
                                   role: str | None = "manager",
                                   reason: str = "assignment_changed") -> int:
    """Cancel stale jobs synchronously, in the active transaction when one exists."""
    if not application_id and not order_id:
        return 0
    return _cancel_with_active_or_new_session(
        lambda db: cancel_pending_for_application_assignment(
            db,
            application_id=application_id,
            order_id=order_id,
            keep_recipient=keep_recipient,
            role=role,
            reason=reason,
        ),
        reason=reason,
    )


def cancel_pending_for_recipient(telegram_id: int, *, role: str | None = None,
                                 reason: str = "access_revoked") -> int:
    """Cancel stale jobs for a revoked recipient synchronously."""
    return _cancel_with_active_or_new_session(
        lambda db: cancel_jobs_for_recipient(db, telegram_id, role=role, reason=reason),
        reason=reason,
    )


def cancel_pending_in_current_transaction(*, application_id: str | None = None,
                                          order_id: str | None = None,
                                          keep_recipient: int | None = None,
                                          role: str | None = "manager",
                                          reason: str = "assignment_changed") -> int:
    """Cancel queued jobs inside the active business transaction only."""
    from bot.crm_transactions import current_session

    db = current_session()
    if db is None or (not application_id and not order_id):
        return 0
    return cancel_pending_for_application_assignment(
        db,
        application_id=application_id,
        keep_recipient=keep_recipient,
        order_id=order_id,
        role=role,
        reason=reason,
    )


def cancel_pending_for_recipient_in_transaction(telegram_id: int, *,
                                                role: str | None = None,
                                                reason: str = "access_revoked") -> int:
    from bot.crm_transactions import current_session

    db = current_session()
    if db is None:
        return 0
    return cancel_jobs_for_recipient(db, telegram_id, role=role, reason=reason)

