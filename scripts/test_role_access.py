"""Role callbacks and WebApp access require an active staff grant."""

import asyncio
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot import storage
from bot.config import settings
from bot.handlers import common
from bot.keyboards import main_menu_kb, role_choice_kb
from bot.webapp_auth import is_administration, is_manager


async def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        storage.DATA_DIR = Path(directory)
        storage.DATA_FILE = Path(directory) / "store.json"
        storage.store = storage.MemoryStore()
        common.store = storage.store
        settings.crm_staff_from_db = False
        settings.crm_database_url = ""
        settings.manager_telegram_ids = "200"
        settings.executor_telegram_ids = "300"
        settings.admin_telegram_ids = "400"

        labels = [row[0].text for row in role_choice_kb().inline_keyboard]
        assert labels == [
            "Заказчик", "Исполнитель", "Менеджер",
            "Администратор", "Суперпользователь",
        ]
        assert common.role_allowed(200, "manager")
        assert not common.role_allowed(201, "manager")
        assert not common.role_allowed(200, "superuser")
        assert not common.role_allowed(200, "unknown")
        assert not is_manager(200)

        callback = SimpleNamespace(
            data="role:manager",
            from_user=SimpleNamespace(id=201),
            answer=AsyncMock(),
            message=SimpleNamespace(edit_text=AsyncMock(), answer=AsyncMock()),
        )
        state = SimpleNamespace(clear=AsyncMock())
        await common.pick_role(callback, state)
        assert storage.store.get_role(201) is None
        callback.answer.assert_awaited_once()
        assert callback.answer.await_args.kwargs["show_alert"] is True
        state.clear.assert_not_awaited()

        storage.store.roles[200] = "manager"
        assert is_manager(200)
        settings.manager_telegram_ids = ""
        assert not is_manager(200)
        from bot.manager_panel_commands import transfer
        from fastapi import HTTPException
        application = storage.store.create_application(100)
        application.manager_panel["owner_id"] = 201
        try:
            await transfer(storage.store, application, SimpleNamespace(telegram_id=201),
                           {"managerId": "200", "reason": "Передача"})
        except HTTPException as exc:
            assert exc.status_code == 422
        else:
            raise AssertionError("Transfer accepted an ungranted manager")
        assert application.manager_panel["owner_id"] == 201
        storage.store.roles[400] = "administrator"
        assert is_administration(400)
        storage.store.roles[400] = "superuser"
        assert not is_administration(400)
        storage.store.roles[400] = "administrator"
        admin_buttons = [button.text for row in main_menu_kb("administrator").keyboard for button in row]
        assert "Новые заявки" not in admin_buttons

        developer_id = 648467402
        settings.developer_telegram_ids = str(developer_id)
        settings.webapp_production = False
        from bot.webapp_auth import is_executor
        from bot.staff_access import is_owner
        from bot.manager_workspace_api import administrator_ids

        for database_roles in (False, True):
            settings.crm_staff_from_db = database_roles
            for role in common.ROLE_NAMES:
                assert common.role_allowed(developer_id, role), role
            assert developer_id in settings.ufs_admin_ids()
            assert developer_id in administrator_ids()
        settings.crm_staff_from_db = False
        callback.from_user.id = developer_id
        callback.bot = None
        callback.message.answer.return_value = SimpleNamespace(message_id=1)
        for role in ("customer", "manager", "customer", "executor", "administrator", "superuser", "customer"):
            callback.data = f"role:{role}"
            await common.pick_role(callback, state)
            assert storage.store.get_role(developer_id) == role
            assert is_manager(developer_id) == (role == "manager")
            assert is_executor(developer_id) == (role == "executor")
            assert is_administration(developer_id) == (role in {"administrator", "superuser"})
        assert not common.role_allowed(developer_id, "unknown")
        assert not common.role_allowed(developer_id + 1, "manager")
        settings.webapp_production = True
        assert not settings.developer_ids()
        assert not is_owner(developer_id)
        for role in ("manager", "executor", "administrator", "superuser"):
            assert not common.role_allowed(developer_id, role), role
        assert developer_id not in settings.ufs_admin_ids()
        settings.webapp_production = False
        settings.developer_telegram_ids = ""
        storage.store.roles[200] = "customer"
        settings.manager_telegram_ids = "200"
        callback.from_user.id = 200
        callback.data = "role:manager"
        await common.pick_role(callback, state)
        assert storage.store.get_role(200) == "customer"

    print("PASS: role grants, developer role switching, active-role auth, production isolation")


if __name__ == "__main__":
    asyncio.run(main())
