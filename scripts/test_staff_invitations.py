"""Staff invitation ownership, single-use and large Telegram ID regression."""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot import crm_db, storage
from bot.config import settings
from bot.staff_access import (
    StaffAccessError, approve_invitation, bootstrap_owner, change_staff_access,
    claim_invitation, create_invitation, is_owner, list_invitations, list_staff,
)
from bot.staff_registry import staff_ids_for_role


def fails(code: str, action) -> None:
    try:
        action()
    except StaffAccessError as exc:
        assert exc.code == code, (exc.code, code)
    else:
        raise AssertionError(f"Expected {code}")


def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        settings.crm_database_url = "sqlite:///" + str(Path(directory) / "staff.sqlite")
        settings.crm_staff_from_db = True
        storage.DATA_DIR = Path(directory)
        storage.DATA_FILE = Path(directory) / "store.json"
        storage.store = storage.MemoryStore()
        owner_id = 9_000_000_000_001
        manager_id = 9_000_000_000_002
        bootstrap_owner(owner_id)
        assert is_owner(owner_id)
        fails("ALREADY_BOOTSTRAPPED", lambda: bootstrap_owner(owner_id + 1))
        fails("FORBIDDEN", lambda: create_invitation(
            actor_id=owner_id + 1, role="manager", name="Чужой",
            bound_id=None, ttl_hours=24,
        ))
        invite = create_invitation(
            actor_id=owner_id, role="manager", name="Менеджер",
            bound_id=manager_id, ttl_hours=24,
        )
        assert invite["token"] not in str(list_invitations(actor_id=owner_id))
        fails("WRONG_ACCOUNT", lambda: claim_invitation(
            token=invite["token"], claimant_id=manager_id + 1,
        ))
        claim = claim_invitation(token=invite["token"], claimant_id=manager_id)
        assert claim["state"] == "claimed"
        assert claim_invitation(token=invite["token"], claimant_id=manager_id) == claim
        fails("FORBIDDEN", lambda: approve_invitation(
            actor_id=manager_id, invitation_id=invite["id"],
        ))
        result = approve_invitation(actor_id=owner_id, invitation_id=invite["id"])
        assert result["telegram_id"] == manager_id
        assert approve_invitation(actor_id=owner_id, invitation_id=invite["id"]) == result
        assert claim_invitation(token=invite["token"], claimant_id=manager_id)["state"] == "approved"
        assert manager_id in staff_ids_for_role("manager")
        conflict = create_invitation(actor_id=owner_id, role="executor", name="Другая роль",
                                     bound_id=manager_id, ttl_hours=24)
        claim_invitation(token=conflict["token"], claimant_id=manager_id)
        fails("ROLE_CONFLICT", lambda: approve_invitation(
            actor_id=owner_id, invitation_id=conflict["id"]))
        from datetime import datetime, timedelta, timezone
        with crm_db.session() as db:
            expired = db.get(crm_db.StaffInvitationRow, conflict["id"])
            expired.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            db.commit()
        assert next(row for row in list_invitations(actor_id=owner_id)
                    if row["id"] == conflict["id"])["state"] == "expired"

        version = next(row["version"] for row in list_staff(actor_id=owner_id)
                       if row["telegram_id"] == manager_id)
        app = storage.store.create_application(123)
        app.status = "awaiting_price"
        app.manager_panel["owner_id"] = manager_id
        fails("ACTIVE_WORK", lambda: change_staff_access(
            actor_id=owner_id, telegram_id=manager_id, role="manager",
            action="revoke", reason="Передача", expected_version=version,
        ))
        app.manager_panel.pop("owner_id")
        revoked = change_staff_access(
            actor_id=owner_id, telegram_id=manager_id, role="manager",
            action="revoke", reason="Передано администратору", expected_version=version,
        )
        assert revoked["state"] == "revoked"
        assert manager_id not in staff_ids_for_role("manager")
    print("PASS: owner bootstrap, bound and single-use invites, approval, revocation lookup")


if __name__ == "__main__":
    main()
