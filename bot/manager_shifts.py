"""CRM-backed manager shift schedule and explicit attendance transitions."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import and_, or_, select, text

from bot import crm_db
from bot.config import settings


class ShiftError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _database() -> None:
    if not crm_db.crm_pg_enabled():
        raise ShiftError("UNAVAILABLE", "База смен не настроена")
    try:
        crm_db.init_crm_db()
    except Exception as exc:
        raise ShiftError("UNAVAILABLE", "База смен недоступна") from exc


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _view(row) -> dict:
    return {
        "id": row.id, "manager_id": row.manager_id,
        "starts_at": _utc(row.starts_at).isoformat(), "ends_at": _utc(row.ends_at).isoformat(),
        "start_deadline": min(_utc(row.ends_at), _utc(row.starts_at) + timedelta(
            minutes=settings.manager_shift_start_grace_minutes)).isoformat(),
        "timezone": row.timezone, "state": row.state,
        "version": row.version, "reason": row.reason,
        "created_by": row.created_by, "updated_at": row.updated_at.isoformat(),
    }


def list_shifts(*, start: datetime, end: datetime, manager_id: int | None = None) -> list[dict]:
    if start.tzinfo is None or end.tzinfo is None or end <= start:
        raise ShiftError("INVALID_PERIOD", "Укажите корректный период")
    _database()
    with crm_db.session() as db:
        query = select(crm_db.ManagerShiftRow).where(
            crm_db.ManagerShiftRow.starts_at < _utc(end),
            crm_db.ManagerShiftRow.ends_at > _utc(start),
        )
        if manager_id is not None:
            query = query.where(crm_db.ManagerShiftRow.manager_id == manager_id)
        rows = db.scalars(query.order_by(crm_db.ManagerShiftRow.starts_at)).all()
        return [_view(row) for row in rows]


def create_shift(*, actor_id: int, manager_id: int, start_local: datetime,
                 end_local: datetime, zone: str, reason: str,
                 repeat_count: int = 1, repeat_days: int = 1) -> dict:
    if not 1 <= repeat_count <= 366 or repeat_days not in {1, 7}:
        raise ShiftError("INVALID_REPEAT", "Выберите ежедневное или еженедельное повторение до 366 смен")
    if manager_id not in settings.manager_ids():
        raise ShiftError("MANAGER_UNAVAILABLE", "Менеджер недоступен")
    if start_local.tzinfo is not None or end_local.tzinfo is not None:
        raise ShiftError("INVALID_PERIOD", "Время начала и окончания задаётся в выбранной зоне")
    try:
        tz = ZoneInfo(zone)
    except ZoneInfoNotFoundError as exc:
        raise ShiftError("INVALID_ZONE", "Неизвестный часовой пояс") from exc
    start = _utc(start_local.replace(tzinfo=tz))
    end = _utc(end_local.replace(tzinfo=tz))
    if end <= start:
        raise ShiftError("INVALID_PERIOD", "Окончание должно быть позже начала")
    if not reason.strip():
        raise ShiftError("REASON_REQUIRED", "Укажите причину создания смены")
    _database()
    with crm_db.session() as db:
        if db.bind.dialect.name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(:manager_id)"), {"manager_id": manager_id})
        shifts = []
        for occurrence in range(repeat_count):
            offset = timedelta(days=repeat_days * occurrence)
            occurrence_start = _utc((start_local + offset).replace(tzinfo=tz))
            occurrence_end = _utc((end_local + offset).replace(tzinfo=tz))
            overlap = db.scalar(select(crm_db.ManagerShiftRow.id).where(
                crm_db.ManagerShiftRow.manager_id == manager_id,
                crm_db.ManagerShiftRow.state.notin_(["cancelled", "missed"]),
                crm_db.ManagerShiftRow.starts_at < occurrence_end,
                crm_db.ManagerShiftRow.ends_at > occurrence_start,
            ))
            if overlap:
                raise ShiftError("OVERLAP", "У менеджера уже есть смена в этот период")
            row = crm_db.ManagerShiftRow(
                id=str(uuid4()), manager_id=manager_id, starts_at=occurrence_start,
                ends_at=occurrence_end, timezone=zone, state="scheduled", version=1,
                created_by=actor_id, reason=reason.strip(), updated_at=datetime.now(timezone.utc),
            )
            db.add(row)
            db.add(crm_db.StaffAuditRow(
                id=str(uuid4()), actor_id=actor_id, subject_id=manager_id,
                role="manager", action="shift.create",
                reason=f"{row.id} · {reason.strip()}", occurred_at=row.updated_at,
            ))
            db.flush()
            shifts.append(row)
        db.commit()
        return {**_view(shifts[0]), "created_ids": [row.id for row in shifts]}


def edit_shift(*, shift_id: str, actor_id: int, expected_version: int,
               start_local: datetime, end_local: datetime, zone: str, reason: str) -> dict:
    if start_local.tzinfo is not None or end_local.tzinfo is not None:
        raise ShiftError("INVALID_PERIOD", "Укажите местное время смены")
    try:
        tz = ZoneInfo(zone)
    except ZoneInfoNotFoundError as exc:
        raise ShiftError("INVALID_ZONE", "Неизвестный часовой пояс") from exc
    start, end = _utc(start_local.replace(tzinfo=tz)), _utc(end_local.replace(tzinfo=tz))
    if end <= start:
        raise ShiftError("INVALID_PERIOD", "Окончание должно быть позже начала")
    if not reason.strip():
        raise ShiftError("REASON_REQUIRED", "Укажите причину корректировки")
    _database()
    with crm_db.session() as db:
        # The manager lock is shared with schedule creation to serialize overlap checks.
        manager_id = db.scalar(select(crm_db.ManagerShiftRow.manager_id).where(
            crm_db.ManagerShiftRow.id == shift_id))
        if manager_id is None:
            raise ShiftError("NOT_FOUND", "Смена не найдена")
        if db.bind.dialect.name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(:manager_id)"), {"manager_id": manager_id})
        row = db.scalar(select(crm_db.ManagerShiftRow).where(
            crm_db.ManagerShiftRow.id == shift_id).with_for_update())
        if row.version != expected_version:
            raise ShiftError("STALE_VERSION", "Смена изменилась. Обновите календарь")
        if row.state != "scheduled":
            raise ShiftError("BAD_STATE", "Корректировать можно запланированную смену")
        overlap = db.scalar(select(crm_db.ManagerShiftRow.id).where(
            crm_db.ManagerShiftRow.manager_id == manager_id,
            crm_db.ManagerShiftRow.id != shift_id,
            crm_db.ManagerShiftRow.state.notin_(["cancelled", "missed"]),
            crm_db.ManagerShiftRow.starts_at < end,
            crm_db.ManagerShiftRow.ends_at > start,
        ))
        if overlap:
            raise ShiftError("OVERLAP", "У менеджера уже есть смена в этот период")
        before = f"{_utc(row.starts_at).isoformat()} — {_utc(row.ends_at).isoformat()}"
        row.starts_at, row.ends_at, row.timezone = start, end, zone
        row.reason = reason.strip()
        row.version += 1
        row.updated_at = datetime.now(timezone.utc)
        db.add(crm_db.StaffAuditRow(
            id=str(uuid4()), actor_id=actor_id, subject_id=manager_id,
            role="manager", action="shift.edit", occurred_at=row.updated_at,
            reason=f"{row.id} · {before} → {start.isoformat()} — {end.isoformat()} · {row.reason}",
        ))
        db.commit()
        return _view(row)


def coverage_gaps(shifts: list[dict], *, start: datetime, end: datetime) -> list[dict]:
    """Return uncovered intervals, merging overlapping shifts across managers."""
    cursor = _utc(start)
    finish = _utc(end)
    gaps = []
    for row in sorted(shifts, key=lambda item: item["starts_at"]):
        if row["state"] in {"cancelled", "missed"}:
            continue
        left = max(_utc(datetime.fromisoformat(row["starts_at"])), cursor)
        right = min(_utc(datetime.fromisoformat(row["ends_at"])), finish)
        if right <= cursor:
            continue
        if left > cursor:
            gaps.append({"starts_at": cursor.isoformat(), "ends_at": left.isoformat()})
        cursor = right
    if cursor < finish:
        gaps.append({"starts_at": cursor.isoformat(), "ends_at": finish.isoformat()})
    return gaps



def advance_due_shifts(*, now: datetime | None = None) -> int:
    """Rebuild due transitions from persisted deadlines on every worker tick."""
    _database()
    now = _utc(now or datetime.now(timezone.utc))
    grace = timedelta(minutes=settings.manager_shift_start_grace_minutes)
    with crm_db.session() as db:
        rows = db.scalars(select(crm_db.ManagerShiftRow).where(or_(
            and_(crm_db.ManagerShiftRow.state == "scheduled", or_(
                crm_db.ManagerShiftRow.starts_at <= now - grace,
                crm_db.ManagerShiftRow.ends_at <= now,
            )),
            and_(crm_db.ManagerShiftRow.state.in_(["active", "break"]),
                 crm_db.ManagerShiftRow.ends_at <= now),
        )).with_for_update(skip_locked=True)).all()
        for row in rows:
            before = row.state
            row.state = "missed" if before == "scheduled" else "ending"
            row.version += 1
            row.updated_at = now
            db.add(crm_db.StaffAuditRow(
                id=str(uuid4()), actor_id=0, subject_id=row.manager_id,
                role="manager", action="shift." + row.state, occurred_at=now,
                reason=f"{row.id} · {before} → {row.state} · Таймер смены",
            ))
        db.commit()
        return len(rows)


async def shift_timer_loop() -> None:
    import asyncio
    import logging

    logger = logging.getLogger(__name__)
    while True:
        if crm_db.crm_pg_enabled():
            try:
                advance_due_shifts()
            except Exception:
                logger.exception("Unable to advance manager shift timers")
        await asyncio.sleep(30)


def change_shift(*, shift_id: str, actor_id: int, action: str,
                 expected_version: int, admin: bool = False) -> dict:
    transitions = {
        "start": ("scheduled", "active"),
        "break": ("active", "break"),
        "resume": ("break", "active"),
        "end": ("active", "ending"),
        "close": ("ending", "closed"),
        "cancel": ("scheduled", "cancelled"),
    }
    if action not in transitions:
        raise ShiftError("INVALID_ACTION", "Действие недоступно")
    _database()
    with crm_db.session() as db:
        row = db.scalar(select(crm_db.ManagerShiftRow)
                        .where(crm_db.ManagerShiftRow.id == shift_id).with_for_update())
        if not row:
            raise ShiftError("NOT_FOUND", "Смена не найдена")
        if not admin and row.manager_id != actor_id:
            raise ShiftError("FORBIDDEN", "Чужая смена недоступна")
        if row.version != expected_version:
            raise ShiftError("STALE_VERSION", "Смена изменилась. Обновите календарь")
        before, after = transitions[action]
        if row.state != before:
            raise ShiftError("BAD_STATE", "Для этого состояния действие недоступно")
        now = datetime.now(timezone.utc)
        if action == "start":
            if now < _utc(row.starts_at):
                raise ShiftError("NOT_STARTED", "Время начала смены ещё не наступило")
            deadline = min(_utc(row.ends_at), _utc(row.starts_at) + timedelta(
                minutes=settings.manager_shift_start_grace_minutes))
            if now >= deadline:
                raise ShiftError("MISSED", "Допустимое время выхода на смену истекло")
        row.state = after
        row.version += 1
        row.updated_at = now
        db.add(crm_db.StaffAuditRow(
            id=str(uuid4()), actor_id=actor_id, subject_id=row.manager_id,
            role="manager", action="shift." + action,
            reason=f"{row.id} · {before} → {after}", occurred_at=now,
        ))
        db.commit()
        return _view(row)
