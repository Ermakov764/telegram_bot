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

    print("PASS: five roles, denied callback, active manager grant, admin menu")


if __name__ == "__main__":
    asyncio.run(main())
