"""Owner API rejects administrator grants and completes a claimed invitation."""

import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from bot import crm_db, storage
from bot.config import settings
from bot.staff_access import bootstrap_owner, claim_invitation
from bot.staff_registry import upsert_staff_role


async def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        settings.crm_database_url = "sqlite:///" + str(Path(directory) / "staff.sqlite")
        settings.crm_staff_from_db = True
        settings.webapp_dev_bypass = True
        settings.webapp_production = False
        storage.DATA_DIR = Path(directory)
        storage.DATA_FILE = Path(directory) / "store.json"
        storage.store = storage.MemoryStore()
        storage.store.roles.update({500: "superuser", 501: "administrator"})
        bootstrap_owner(500)
        upsert_staff_role(telegram_id=501, role="administrator")

        import bot.webapp_api as api
        transport = httpx.ASGITransport(app=api.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            owner = {"X-Dev-Admin-Id": "500"}
            admin = {"X-Dev-Admin-Id": "501"}
            assert (await client.get("/api/owner/invitations", headers=admin)).status_code == 403
            denied = await client.post("/api/owner/invitations", headers=admin,
                                       json={"name": "Test", "role": "manager"})
            assert denied.status_code == 403
            invite = await client.post("/api/owner/invitations", headers=owner,
                                       json={"name": "Manager", "role": "manager", "bound_id": "9000000000003"})
            assert invite.status_code == 200, invite.text
            data = invite.json()
            assert "token" in data and "token" not in str((await client.get(
                "/api/owner/invitations", headers=owner)).json())
            claim_invitation(token=data["token"], claimant_id=9_000_000_000_003)
            assert (await client.post(f"/api/owner/invitations/{data['id']}/approve", headers=admin)).status_code == 403
            approved = await client.post(f"/api/owner/invitations/{data['id']}/approve", headers=owner)
            assert approved.status_code == 200, approved.text
            assert approved.json()["telegram_id"] == 9_000_000_000_003
            staff = await client.get("/api/owner/staff", headers=owner)
            assert staff.status_code == 200 and any(
                row["telegram_id"] == 9_000_000_000_003 for row in staff.json()["staff"]
            )
            row = next(row for row in staff.json()["staff"] if row["telegram_id"] == 9_000_000_000_003)
            denied_revoke = await client.post(
                f"/api/owner/staff/9000000000003/manager/revoke", headers=admin,
                json={"reason": "test", "expected_version": row["version"]},
            )
            assert denied_revoke.status_code == 403
            revoked = await client.post(
                f"/api/owner/staff/9000000000003/manager/revoke", headers=owner,
                json={"reason": "Передано", "expected_version": row["version"]},
            )
            assert revoked.status_code == 200, revoked.text
            stale = await client.post(
                f"/api/owner/staff/9000000000003/manager/revoke", headers=owner,
                json={"reason": "Повтор", "expected_version": row["version"]},
            )
            assert stale.status_code == 409
            executor = await client.post("/api/admin/executors/invites", headers=admin,
                                         json={"name": "Executor", "ttl_hours": 24})
            assert executor.status_code == 200, executor.text
            assert executor.json()["token"]
    print("PASS: owner invitation API, admin separation, large ID and executor invitation")


if __name__ == "__main__":
    asyncio.run(main())
