import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.types import MenuButtonCommands, MenuButtonWebApp
from bot.config import settings
from bot.menu_kb import update_panel_menu


@pytest.mark.parametrize(('role', 'path'), [('manager', ''), ('administrator', '/admin'), ('superuser', '/owner'), ('executor', '/executor/payments')])
def test_panel_menu_opens_role_destination(monkeypatch, role, path):
    monkeypatch.setattr(settings, 'webapp_public_url', 'https://app.example.org/')
    bot = SimpleNamespace(set_chat_menu_button=AsyncMock())
    asyncio.run(update_panel_menu(bot, 123, role))
    args = bot.set_chat_menu_button.call_args.kwargs
    assert args['chat_id'] == 123
    assert isinstance(args['menu_button'], MenuButtonWebApp)
    assert args['menu_button'].text == {'manager': 'Панель', 'administrator': 'Админ-панель', 'superuser': 'Кабинет владельца', 'executor': 'Мои выплаты'}[role]
    assert args['menu_button'].web_app.url == 'https://app.example.org' + path


@pytest.mark.parametrize('role', ['customer'])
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


def test_administrator_has_work_actions_without_duplicate_panel():
    from bot.keyboards import main_menu_kb
    labels = [button.text for row in main_menu_kb('administrator').keyboard for button in row]
    assert set(labels) == {'Сводка', 'Команда', 'Требует внимания', 'Непрочитанные'}


@pytest.mark.parametrize('role', ['manager', 'customer', 'executor'])
def test_admin_summaries_require_selected_admin_role(monkeypatch, role):
    from bot.handlers import administrator
    monkeypatch.setattr(administrator, 'current_role', AsyncMock(return_value=role))
    bootstrap = AsyncMock()
    monkeypatch.setattr(administrator, 'get_bootstrap', bootstrap)
    message = SimpleNamespace(from_user=SimpleNamespace(id=123), answer=AsyncMock())
    asyncio.run(administrator.admin_summary(message))
    bootstrap.assert_not_awaited()
    message.answer.assert_not_awaited()


@pytest.mark.parametrize('label', ['Сводка', 'Команда', 'Требует внимания', 'Непрочитанные'])
def test_admin_work_buttons_return_summary(monkeypatch, label):
    from bot.handlers import administrator
    monkeypatch.setattr(administrator, 'current_role', AsyncMock(return_value='administrator'))
    monkeypatch.setattr(administrator, 'is_administration', lambda uid: True)
    monkeypatch.setattr(administrator, 'main_menu_for_user', lambda uid: None)
    data = dict(counts=dict(free=2, activeOrders=3, late=1, orphan=0, reconcile=0),
                managers=[dict(name='<Manager>', apps=2, orders=3, late=1)], executors=[],
                handoffsPending=0, adminUnread=2, noticesUnread=1)
    monkeypatch.setattr(administrator, 'get_bootstrap', AsyncMock(return_value=data))
    message = SimpleNamespace(text=label, from_user=SimpleNamespace(id=123, username=None), answer=AsyncMock())
    asyncio.run(administrator.admin_summary(message))
    message.answer.assert_awaited_once()
    assert label in message.answer.call_args.args[0]
    assert '<Manager>' not in message.answer.call_args.args[0]


def test_executor_keyboard_has_no_duplicate_payments():
    from bot.keyboards import main_menu_kb
    labels = [button.text for row in main_menu_kb('executor').keyboard for button in row]
    assert 'Мои выплаты' not in labels
    assert 'Написать менеджеру' in labels


def test_old_payments_button_updates_menu_without_message(monkeypatch):
    from bot.handlers.executor import my_payments
    update = AsyncMock()
    monkeypatch.setattr('bot.menu_kb.update_panel_menu', update)
    message = SimpleNamespace(bot=object(), from_user=SimpleNamespace(id=123), answer=AsyncMock())
    asyncio.run(my_payments(message, AsyncMock()))
    update.assert_awaited_once_with(message.bot, 123, 'executor')
    message.answer.assert_not_awaited()
