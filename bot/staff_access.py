"""One-time staff invitations and grants stored in the CRM database."""

from __future__ import annotations

from bot.domain_statuses import TERMINAL_STATUSES

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import select

from bot import crm_db
from bot.staff_registry import lock_staff_account
from bot.staff_registry import staff_ids_for_role

STAFF_ROLES = {"manager", "administrator", "executor"}
INVITE_TTLS = {2}


class StaffAccessError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _db_ready() -> None:
    if not crm_db.crm_pg_enabled():
        raise StaffAccessError("UNAVAILABLE", "База сотрудников не настроена")
    try:
        crm_db.init_crm_db()
    except Exception as exc:
        raise StaffAccessError("UNAVAILABLE", "База сотрудников временно недоступна") from exc


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _audit(db, *, actor: int, subject: int | None, role: str, action: str, reason: str) -> None:
    db.add(crm_db.StaffAuditRow(
        id=str(uuid4()), actor_id=actor, subject_id=subject, role=role,
        action=action, reason=reason, occurred_at=_now(),
    ))


def is_owner(telegram_id: int) -> bool:
    from bot.config import settings

    if telegram_id in settings.developer_ids():
        return True
    if not crm_db.crm_pg_enabled():
        return False
    _db_ready()
    with crm_db.session() as db:
        grant = db.get(crm_db.StaffGrantRow, (telegram_id, "superuser"))
        return bool(grant and grant.state == "active")


def bootstrap_owner(telegram_id: int) -> None:
    """Explicit one-time operation. The environment value never grants access at runtime."""
    if telegram_id <= 0 or telegram_id >= 2**63:
        raise StaffAccessError("INVALID_ID", "Некорректный Telegram ID")
    _db_ready()
    with crm_db.session() as db:
        if db.get(crm_db.StaffBootstrapRow, "owner") is not None:
            raise StaffAccessError("ALREADY_BOOTSTRAPPED", "Владелец уже назначен")
        db.add(crm_db.StaffBootstrapRow(id="owner", owner_id=telegram_id, created_at=_now()))
        db.add(crm_db.StaffGrantRow(
            telegram_id=telegram_id, role="superuser", state="active",
            version=1, issued_by=telegram_id, note="one-time bootstrap", updated_at=_now(),
        ))
        _audit(db, actor=telegram_id, subject=telegram_id, role="superuser",
               action="bootstrap", reason="one-time bootstrap")
        db.commit()


def create_invitation(*, actor_id: int, role: str, name: str,
                      bound_id: int | None, ttl_hours: int, note: str = "") -> dict:
    if role not in STAFF_ROLES or ttl_hours not in INVITE_TTLS:
        raise StaffAccessError("INVALID_INVITATION", "Некорректные параметры приглашения")
    if not name.strip() or len(name) > 120 or len(note) > 500:
        raise StaffAccessError("INVALID_INVITATION", "Укажите имя сотрудника")
    if bound_id is None or bound_id <= 0 or bound_id >= 2**63:
        raise StaffAccessError("INVALID_ID", "Некорректный Telegram ID")
    if not is_owner(actor_id) and not (role == "executor" and actor_id in staff_ids_for_role("administrator")):
        raise StaffAccessError("FORBIDDEN", "Недостаточно полномочий")
    _db_ready()
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
    invitation_id = str(uuid4())
    expires_at = _now() + timedelta(hours=ttl_hours)
    with crm_db.session() as db:
        db.add(crm_db.StaffInvitationRow(
            id=invitation_id, token_hash=token_hash, role=role,
            name=name.strip(), note=note.strip() or None,
            bound_id=bound_id, claimed_id=None, issued_by=actor_id,
            state="created", version=1, expires_at=expires_at, updated_at=_now(),
        ))
        _audit(db, actor=actor_id, subject=bound_id, role=role,
               action="invite", reason=note.strip() or "invitation")
        db.commit()
    return {"id": invitation_id, "token": token, "expires_at": expires_at.isoformat()}


def _require_customer_work_finished(telegram_id: int) -> None:
    from bot.storage import store

    orders = [order for order in store.orders.values() if order.customer_telegram_id == telegram_id]
    unfinished_orders = any(order.status not in TERMINAL_STATUSES for order in orders)
    ordered_applications = {order.application_id for order in orders}
    unfinished_applications = any(
        app.customer_telegram_id == telegram_id
        and app.id not in ordered_applications
        and app.status not in TERMINAL_STATUSES | {"draft"}
        for app in store.applications.values()
    )
    if unfinished_orders or unfinished_applications:
        raise StaffAccessError(
            "ACTIVE_CUSTOMER_WORK",
            "Извините, сначала дождитесь завершения всех заявок и заказов. "
            "После этого снова откройте приглашение.",
        )


def claim_invitation(*, token: str, claimant_id: int) -> dict:
    if not token or len(token) > 128 or claimant_id <= 0:
        raise StaffAccessError("INVALID_TOKEN", "Приглашение недействительно")
    _db_ready()
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    with crm_db.session() as db:
        row = db.scalar(select(crm_db.StaffInvitationRow)
                        .where(crm_db.StaffInvitationRow.token_hash == digest)
                        .with_for_update())
        if row is None:
            raise StaffAccessError("INVALID_TOKEN", "Приглашение недействительно")
        if row.bound_id != claimant_id:
            raise StaffAccessError("WRONG_ACCOUNT", "Приглашение предназначено другому аккаунту")
        if row.state == "approved" and row.claimed_id == claimant_id:
            return {"id": row.id, "role": row.role, "name": row.name, "state": row.state}
        if row.expires_at.replace(tzinfo=timezone.utc) < _now():
            raise StaffAccessError("EXPIRED", "Приглашение истекло. Запросите новое")
        _require_customer_work_finished(claimant_id)
        if row.state not in {"created", "claimed"} or (row.claimed_id is not None and row.claimed_id != claimant_id):
            raise StaffAccessError("USED_TOKEN", "Приглашение уже использовано")
        # Check before consuming the invitation, including the claimant's staff work.
        for previous_role in STAFF_ROLES:
            if previous_role != row.role and _active_work(claimant_id, previous_role):
                raise StaffAccessError("ACTIVE_WORK", "Извините, сначала завершите все текущие работы.")
        row.claimed_id = claimant_id
        row.state = "claimed"
        row.version += 1
        row.updated_at = _now()
        _audit(db, actor=claimant_id, subject=claimant_id, role=row.role,
               action="claim", reason=row.id)
        _activate_invitation(db, row, actor_id=row.issued_by)
        db.commit()
        return {"id": row.id, "role": row.role, "name": row.name, "state": row.state}


def list_invitations(*, actor_id: int) -> list[dict]:
    if not is_owner(actor_id):
        raise StaffAccessError("FORBIDDEN", "Доступ только владельцу")
    _db_ready()
    with crm_db.session() as db:
        rows = db.scalars(select(crm_db.StaffInvitationRow)
                          .order_by(crm_db.StaffInvitationRow.updated_at.desc())
                          .limit(100)).all()
        return [{
            "id": row.id, "name": row.name, "role": row.role,
            "bound_id": row.bound_id, "claimed_id": row.claimed_id,
            "state": "expired" if row.state in {"created", "claimed"} and row.expires_at.replace(tzinfo=timezone.utc) < _now() else row.state,
            "expires_at": row.expires_at.isoformat(), "issuer": row.issued_by,
        } for row in rows]


def approve_invitation(*, actor_id: int, invitation_id: str) -> dict:
    if not is_owner(actor_id):
        raise StaffAccessError("FORBIDDEN", "Доступ только владельцу")
    _db_ready()
    with crm_db.session() as db:
        row = db.scalar(select(crm_db.StaffInvitationRow)
                        .where(crm_db.StaffInvitationRow.id == invitation_id)
                        .with_for_update())
        if row is None:
            raise StaffAccessError("NOT_FOUND", "Приглашение не найдено")
        if row.state == "approved":
            return {"id": row.id, "telegram_id": row.claimed_id, "role": row.role}
        if row.state != "claimed" or row.claimed_id is None:
            raise StaffAccessError("NOT_CLAIMED", "Сотрудник ещё не принял приглашение")
        if row.expires_at.replace(tzinfo=timezone.utc) < _now():
            raise StaffAccessError("EXPIRED", "Приглашение истекло. Запросите новое")
        _activate_invitation(db, row, actor_id=actor_id)
        db.commit()
        return {"id": row.id, "telegram_id": row.claimed_id, "role": row.role}


def _activate_invitation(db, row, *, actor_id: int) -> None:
    from bot.storage import store

    _require_customer_work_finished(row.claimed_id)
    lock_staff_account(db, row.claimed_id)
    active = db.scalars(select(crm_db.StaffGrantRow)
                        .where(crm_db.StaffGrantRow.telegram_id == row.claimed_id,
                               crm_db.StaffGrantRow.state == "active")
                        .with_for_update()).all()
    for previous in active:
        if previous.role in {row.role, "ufs_admin"}:
            continue
        if previous.role == "superuser" or _active_work(row.claimed_id, previous.role):
            raise StaffAccessError("ACTIVE_WORK", "Извините, сначала завершите все текущие работы.")
        previous.state = "revoked"
        previous.version += 1
        previous.updated_at = _now()
        _audit(db, actor=actor_id, subject=row.claimed_id, role=previous.role,
               action="revoke", reason="Переход по персональному приглашению")
    legacy = db.get(crm_db.StaffRoleRow, row.claimed_id)
    if legacy and legacy.active and legacy.role not in {row.role, "ufs_admin"}:
        if legacy.role == "superuser" or _active_work(row.claimed_id, legacy.role):
            raise StaffAccessError("ACTIVE_WORK", "Извините, сначала завершите все текущие работы.")
        legacy.active = 0
    grant = db.get(crm_db.StaffGrantRow, (row.claimed_id, row.role))
    if grant is None:
        grant = crm_db.StaffGrantRow(
            telegram_id=row.claimed_id, role=row.role, state="active",
            version=1, issued_by=actor_id, note=row.note, updated_at=_now(),
        )
        db.add(grant)
    else:
        grant.state = "active"
        grant.version += 1
        grant.issued_by = actor_id
        grant.updated_at = _now()
    store.roles[row.claimed_id] = row.role
    store.save()
    store.clear_customer_active_dialog(row.claimed_id)
    row.state = "approved"
    row.version += 1
    row.updated_at = _now()
    _audit(db, actor=actor_id, subject=row.claimed_id, role=row.role,
           action="grant", reason=row.id)


def _active_work(telegram_id: int, role: str) -> int:
    from bot import manager_panel, storage

    st = storage.store
    if role == "manager":
        applications = sum(
            manager_panel.owner(st, app) == telegram_id
            and app.status not in TERMINAL_STATUSES
            and (not (order := st.order_for_application(app.id)) or order.status not in TERMINAL_STATUSES)
            for app in st.applications.values()
        )
        tasks = sum(task.claimed_by == telegram_id and task.status in {"queued", "claimed"}
                    for task in st.work_tasks.values())
        return applications + tasks
    if role == "executor":
        return sum(
            order.executor_telegram_id == telegram_id and order.status not in TERMINAL_STATUSES
            for order in st.orders.values()
        )
    return 0


def list_staff(*, actor_id: int) -> list[dict]:
    if not is_owner(actor_id):
        raise StaffAccessError("FORBIDDEN", "Доступ только владельцу")
    _db_ready()
    with crm_db.session() as db:
        grants = db.scalars(select(crm_db.StaffGrantRow)
                            .order_by(crm_db.StaffGrantRow.updated_at.desc())).all()
        known_roles = {(row.telegram_id, row.role) for row in grants}
        legacy = db.scalars(select(crm_db.StaffRoleRow)).all()
        rows = [
            {"telegram_id": row.telegram_id, "role": row.role, "state": row.state,
             "version": row.version, "issued_by": row.issued_by,
             "updated_at": row.updated_at.isoformat(),
             "active_work": _active_work(row.telegram_id, row.role)}
            for row in grants
        ]
        rows.extend(
            {"telegram_id": row.telegram_id, "role": row.role,
             "state": "active" if row.active else "revoked", "version": 0,
             "issued_by": 0, "updated_at": row.updated_at.isoformat(),
             "active_work": _active_work(row.telegram_id, row.role)}
            for row in legacy if (row.telegram_id, row.role) not in known_roles
        )
        return rows


def list_access_audit(*, actor_id: int, limit: int = 100) -> list[dict]:
    if not is_owner(actor_id):
        raise StaffAccessError("FORBIDDEN", "Доступ только владельцу")
    _db_ready()
    with crm_db.session() as db:
        rows = db.scalars(select(crm_db.StaffAuditRow)
                          .order_by(crm_db.StaffAuditRow.occurred_at.desc())
                          .limit(min(max(limit, 1), 200))).all()
        return [{"actor_id": row.actor_id, "subject_id": row.subject_id,
                 "role": row.role, "action": row.action, "reason": row.reason,
                 "occurred_at": row.occurred_at.isoformat()} for row in rows]


def change_staff_access(*, actor_id: int, telegram_id: int, role: str,
                        action: str, reason: str, expected_version: int) -> dict:
    if not is_owner(actor_id):
        raise StaffAccessError("FORBIDDEN", "Доступ только владельцу")
    if role not in STAFF_ROLES or action not in {"suspend", "restore", "revoke"}:
        raise StaffAccessError("INVALID_ACTION", "Недопустимое изменение доступа")
    if not reason.strip():
        raise StaffAccessError("REASON_REQUIRED", "Укажите причину")
    _db_ready()
    with crm_db.session() as db:
        lock_staff_account(db, telegram_id)
        row = db.scalar(select(crm_db.StaffGrantRow)
                        .where(crm_db.StaffGrantRow.telegram_id == telegram_id,
                               crm_db.StaffGrantRow.role == role).with_for_update())
        if row is None:
            legacy = db.get(crm_db.StaffRoleRow, telegram_id)
            if not legacy or legacy.role != role:
                raise StaffAccessError("NOT_FOUND", "Полномочие не найдено")
            current_state = "active" if legacy.active else "revoked"
            version = 0
        else:
            current_state = row.state
            version = row.version
        if version != expected_version:
            raise StaffAccessError("STALE_VERSION", "Данные изменились. Обновите список")
        allowed = {"suspend": {"active"}, "restore": {"suspended"},
                   "revoke": {"active", "suspended"}}
        if current_state not in allowed[action]:
            raise StaffAccessError("BAD_STATE", "Действие недоступно для этого состояния")
        if action == "restore":
            active = db.scalars(select(crm_db.StaffGrantRow)
                                .where(crm_db.StaffGrantRow.telegram_id == telegram_id,
                                       crm_db.StaffGrantRow.state == "active").with_for_update()).all()
            if any(grant.role not in {role, "ufs_admin"} for grant in active):
                raise StaffAccessError("ROLE_CONFLICT", "У сотрудника уже есть другая роль")
        if row is None:
            row = crm_db.StaffGrantRow(
                telegram_id=telegram_id, role=role, state=current_state,
                version=0, issued_by=actor_id, updated_at=_now(),
            )
            db.add(row)
        row.state = {"suspend": "suspended", "restore": "active", "revoke": "revoked"}[action]
        row.version = version + 1
        row.updated_at = _now()
        _audit(db, actor=actor_id, subject=telegram_id, role=role,
               action=action, reason=reason.strip())
        if action in {"suspend", "revoke"}:
            from bot.notification_access import cancel_jobs_for_recipient

            cancel_jobs_for_recipient(db, telegram_id, role=role, reason="access_revoked")
        db.commit()
        return {"telegram_id": telegram_id, "role": role, "state": row.state,
                "version": row.version}
