import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.types import MenuButtonCommands, MenuButtonWebApp
from bot.config import settings
from bot.menu_kb import update_panel_menu


@pytest.mark.parametrize(('role', 'path'), [('manager', ''), ('administrator', '/admin'), ('superuser', '/owner')])
def test_panel_menu_opens_role_destination(monkeypatch, role, path):
    monkeypatch.setattr(settings, 'webapp_public_url', 'https://app.example.org/')
    bot = SimpleNamespace(set_chat_menu_button=AsyncMock())
    asyncio.run(update_panel_menu(bot, 123, role))
    args = bot.set_chat_menu_button.call_args.kwargs
    assert args['chat_id'] == 123
    assert isinstance(args['menu_button'], MenuButtonWebApp)
    assert args['menu_button'].web_app.url == 'https://app.example.org' + path


@pytest.mark.parametrize('role', ['customer', 'executor'])
def test_other_roles_reset_previous_panel(monkeypatch, role):
    monkeypatch.setattr(settings, 'webapp_public_url', 'https://app.example.org')
    bot = SimpleNamespace(set_chat_menu_button=AsyncMock())
    asyncio.run(update_panel_menu(bot, 123, role))
    assert isinstance(bot.set_chat_menu_button.call_args.kwargs['menu_button'], MenuButtonCommands)


def test_manager_keyboard_has_no_duplicate_panel(monkeypatch):
    from bot.keyboards import main_menu_kb
    monkeypatch.setattr(settings, 'webapp_public_url', 'https://app.example.org')
    labels = [button.text for row in main_menu_kb('manager', admin_panel=True).keyboard for button in row]
    assert '📱 Панель' not in labels
    assert '🛡 Админ-панель' not in labels


def test_old_panel_button_does_not_send_launch_message():
    from bot.handlers.manager import mgr_webapp_panel_hint
    message = SimpleNamespace(answer=AsyncMock())
    asyncio.run(mgr_webapp_panel_hint(message))
    message.answer.assert_not_awaited()
