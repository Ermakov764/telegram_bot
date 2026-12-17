import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from bot import role_access, storage
from bot.config import settings
from bot.keyboards import main_menu_kb


@pytest.fixture
def roles(monkeypatch):
    selected = {1: 'superuser', 2: 'manager', 3: 'customer'}
    monkeypatch.setattr('bot.staff_access.is_owner', lambda uid: uid == 1)
    monkeypatch.setattr(settings, 'crm_api_base_url', '')
    monkeypatch.setattr(type(settings), 'manager_ids', lambda self: {2})
    monkeypatch.setattr(type(settings), 'executor_ids', lambda self: set())
    monkeypatch.setattr(storage, 'store', SimpleNamespace(
        get_role=selected.get, set_role=lambda uid, role: selected.update({uid: role}),
    ))
    return selected


def test_owner_can_select_each_role_without_changing_grants(roles):
    for role in ('customer', 'executor', 'manager', 'administrator', 'superuser'):
        assert asyncio.run(role_access.select_role(1, role)) is None
        assert roles[1] == role
    assert asyncio.run(role_access.select_role(1, 'unknown'))
    assert roles[1] == 'superuser'


def test_regular_users_cannot_switch_via_old_callback(roles):
    assert asyncio.run(role_access.select_role(2, 'customer'))
    assert asyncio.run(role_access.select_role(3, 'manager'))
    assert roles[2] == 'manager'
    assert roles[3] == 'customer'
    assert asyncio.run(role_access.select_role(2, 'manager')) is None


@pytest.mark.parametrize('role', ['customer', 'executor', 'manager', 'administrator', 'superuser'])
def test_keyboard_switch_is_owner_only(role):
    for allowed in (False, True):
        keyboard = main_menu_kb(role, can_switch_role=allowed)
        labels = [button.text for row in keyboard.keyboard for button in row]
        assert ('Сменить роль' in labels) is allowed


def test_owner_selected_staff_modes_are_authorized(roles):
    from bot.webapp_auth import is_manager, is_executor, is_administration
    for role, check in [('manager', is_manager), ('executor', is_executor), ('administrator', is_administration)]:
        roles[1] = role
        assert check(1)


def test_denied_switch_does_not_clear_dialog(roles, monkeypatch):
    from bot.handlers.common import change_role
    monkeypatch.setattr('bot.handlers.common.main_menu_for_user', Mock(return_value=None))
    message = SimpleNamespace(from_user=SimpleNamespace(id=2), answer=AsyncMock())
    state = AsyncMock()
    asyncio.run(change_role(message, state))
    state.clear.assert_not_awaited()
    message.answer.assert_awaited_once()


def test_internal_api_applies_same_switch_restriction(roles, monkeypatch):
    from fastapi import HTTPException
    from bot import internal_api
    monkeypatch.setattr(internal_api, 'store', storage.store)
    monkeypatch.setattr(internal_api, 'audit_route_denial', Mock())
    call = SimpleNamespace(acting_user_id=2)
    with pytest.raises(HTTPException) as error:
        asyncio.run(internal_api.select_role(internal_api.RoleSelectIn(role='customer'), call))
    assert error.value.status_code == 403
    assert roles[2] == 'manager'


def test_owner_start_always_offers_roles(roles, monkeypatch):
    from bot.handlers import common
    monkeypatch.setattr('bot.owner_events.resolve_start', Mock())
    message = SimpleNamespace(
        text='/start', from_user=SimpleNamespace(id=1), message_id=10, answer=AsyncMock(),
    )
    state = AsyncMock()
    asyncio.run(common.cmd_start(message, state))
    keyboard = message.answer.await_args.kwargs['reply_markup']
    assert {button.callback_data for row in keyboard.inline_keyboard for button in row} == {
        'role:customer', 'role:executor', 'role:manager', 'role:administrator', 'role:superuser',
    }
