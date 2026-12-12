"""Shift overlap, midnight, actor scope and optimistic state transitions."""

import asyncio
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from bot import storage
from bot.config import settings
from bot.staff_registry import upsert_staff_role


async def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        settings.manager_shifts_enabled = True
        settings.crm_database_url = "sqlite:///" + str(Path(directory) / "shifts.sqlite")
        settings.crm_staff_from_db = True
        settings.webapp_dev_bypass = True
        settings.webapp_production = False
        storage.DATA_DIR = Path(directory)
        storage.DATA_FILE = Path(directory) / "store.json"
        storage.store = storage.MemoryStore()
        storage.store.roles.update({2: "manager", 3: "manager", 4: "administrator"})
        for uid, role in ((2, "manager"), (3, "manager"), (4, "administrator")):
            upsert_staff_role(telegram_id=uid, role=role)

        import bot.webapp_api as api
        transport = httpx.ASGITransport(app=api.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            admin = {"X-Dev-Admin-Id": "4"}
            manager = {"X-Dev-Manager-Id": "2"}
            other = {"X-Dev-Manager-Id": "3"}
            day = datetime.now(ZoneInfo("Europe/Moscow")).date() + timedelta(days=1)
            late = datetime.combine(day, datetime.min.time()).replace(hour=20)
            early = late + timedelta(hours=12)
            payload = {"manager_id": 2, "start_local": late.isoformat(),
                       "end_local": early.isoformat(), "timezone": "Europe/Moscow",
                       "reason": "График"}
            created = await client.post("/api/admin/shifts", headers=admin, json=payload)
            assert created.status_code == 200, created.text
            row = created.json()
            assert row["state"] == "scheduled"
            assert row["starts_at"].endswith("+00:00")
            assert row["ends_at"].endswith("+00:00")
            duplicate = await client.post("/api/admin/shifts", headers=admin, json=payload)
            assert duplicate.status_code == 409
            from_time = (late.replace(tzinfo=ZoneInfo("Europe/Moscow")) - timedelta(hours=1)).isoformat()
            to_time = (early.replace(tzinfo=ZoneInfo("Europe/Moscow")) + timedelta(hours=1)).isoformat()
            visible = await client.get("/api/manager/shifts", headers=manager,
                                       params={"start": from_time, "end": to_time})
            assert len(visible.json()["shifts"]) == 1
            assert (await client.get("/api/manager/shifts", headers=other,
                                     params={"start": from_time, "end": to_time})).json()["shifts"] == []
            denied = await client.post(f"/api/manager/shifts/{row['id']}/cancel",
                                       headers=other, json={"expected_version": 1})
            assert denied.status_code == 403
            premature = await client.post(f"/api/manager/shifts/{row['id']}/start",
                                          headers=manager, json={"expected_version": 1})
            assert premature.status_code == 409, premature.text
            cancelled = await client.post(f"/api/manager/shifts/{row['id']}/cancel",
                                          headers=manager, json={"expected_version": 1})
            assert cancelled.status_code == 200, cancelled.text
            assert cancelled.json()["state"] == "cancelled"
            stale = await client.post(f"/api/manager/shifts/{row['id']}/cancel",
                                      headers=manager, json={"expected_version": 1})
            assert stale.status_code == 409
            now = datetime.now(ZoneInfo("Europe/Moscow")).replace(tzinfo=None)
            payload.update(start_local=(now - timedelta(minutes=5)).isoformat(),
                           end_local=(now + timedelta(hours=1)).isoformat())
            current = await client.post("/api/admin/shifts", headers=admin, json=payload)
            assert current.status_code == 200, current.text
            current = current.json()
            from bot.handlers.manager_shift import shift_screen, shift_callback
            from types import SimpleNamespace
            from unittest.mock import AsyncMock
            text, keyboard = shift_screen(2)
            assert "Запланирована" in text
            assert any(button.text == "Начать смену" for line in keyboard.inline_keyboard for button in line)
            callback = SimpleNamespace(
                data="shift:refresh", from_user=SimpleNamespace(id=2),
                answer=AsyncMock(), message=SimpleNamespace(edit_text=AsyncMock()),
            )
            await shift_callback(callback)
            callback.message.edit_text.assert_awaited_once()
            callback.from_user.id = 1
            callback.answer.reset_mock()
            await shift_callback(callback)
            assert callback.answer.await_args.kwargs["show_alert"] is True

            for version, action, state in ((1, "start", "active"), (2, "break", "break"),
                                           (3, "resume", "active"), (4, "end", "ending"),
                                           (5, "close", "closed")):
                changed = await client.post(f"/api/manager/shifts/{current['id']}/{action}",
                                            headers=manager, json={"expected_version": version})
                assert changed.status_code == 200, changed.text
                assert changed.json()["state"] == state
            from bot import crm_db
            from sqlalchemy import select
            with crm_db.session() as db:
                events = db.scalars(select(crm_db.StaffAuditRow).where(
                    crm_db.StaffAuditRow.action.like("shift.%"))).all()
                assert len(events) == 8
            payload.update(start_local=late.isoformat(), end_local=early.isoformat(), repeat_count=3)
            repeated = await client.post("/api/admin/shifts", headers=admin, json=payload)
            assert repeated.status_code == 200, repeated.text
            assert len(repeated.json()["created_ids"]) == 3
            # A conflict in the second occurrence must roll back the first one too.
            payload.update(start_local=(late - timedelta(days=1)).isoformat(),
                           end_local=(early - timedelta(days=1)).isoformat())
            conflict = await client.post("/api/admin/shifts", headers=admin, json=payload)
            assert conflict.status_code == 409, conflict.text
            from bot.manager_shifts import list_shifts, coverage_gaps
            left = (late - timedelta(days=1)).replace(tzinfo=ZoneInfo("Europe/Moscow"))
            right = (early + timedelta(days=3)).replace(tzinfo=ZoneInfo("Europe/Moscow"))
            shifts = list_shifts(start=left, end=right, manager_id=2)
            scheduled = [item for item in shifts if item["state"] == "scheduled"]
            assert len(scheduled) == 3
            gaps = coverage_gaps(scheduled, start=left, end=right)
            assert len(gaps) == 4
            calendar = await client.get("/api/admin/shifts", headers=admin,
                                        params={"start": left.isoformat(), "end": right.isoformat()})
            assert calendar.status_code == 200
            assert "coverage_gaps" in calendar.json()
            edit_id = scheduled[0]["id"]
            edited_payload = {
                "start_local": (late + timedelta(minutes=30)).isoformat(),
                "end_local": early.isoformat(), "timezone": "Europe/Moscow",
                "reason": "Изменение графика", "expected_version": 1,
            }
            edited = await client.patch(f"/api/admin/shifts/{edit_id}", headers=admin, json=edited_payload)
            assert edited.status_code == 200, edited.text
            assert edited.json()["version"] == 2
            stale_edit = await client.patch(f"/api/admin/shifts/{edit_id}", headers=admin, json=edited_payload)
            assert stale_edit.status_code == 409
            denied_edit = await client.patch(f"/api/admin/shifts/{edit_id}", headers=manager, json=edited_payload)
            assert denied_edit.status_code == 401, denied_edit.text
            from bot.manager_shifts import advance_due_shifts, change_shift, create_shift
            from datetime import timezone
            timer_now = datetime.now(timezone.utc)
            missed = create_shift(actor_id=4, manager_id=3,
                                  start_local=now - timedelta(hours=2),
                                  end_local=now - timedelta(hours=1),
                                  zone="Europe/Moscow", reason="Проверка пропуска")
            ending = create_shift(actor_id=4, manager_id=3,
                                  start_local=now - timedelta(minutes=5),
                                  end_local=now + timedelta(minutes=5),
                                  zone="Europe/Moscow", reason="Проверка окончания")
            change_shift(shift_id=ending["id"], actor_id=3, action="start", expected_version=1)
            change_shift(shift_id=ending["id"], actor_id=3, action="break", expected_version=2)
            assert advance_due_shifts(now=timer_now + timedelta(minutes=10)) == 2
            assert advance_due_shifts(now=timer_now + timedelta(minutes=10)) == 0
            with crm_db.session() as db:
                assert db.get(crm_db.ManagerShiftRow, missed["id"]).state == "missed"
                assert db.get(crm_db.ManagerShiftRow, ending["id"]).state == "ending"
            # A fresh engine reconstructs the schedule after a process restart.
            crm_db._engine.dispose()
            crm_db._engine = crm_db._Session = None
            assert advance_due_shifts(now=timer_now + timedelta(minutes=10)) == 0



    print("PASS: shift lifecycle, scope, overlap, audit, recurring rollback and coverage")


if __name__ == "__main__":
    asyncio.run(main())
