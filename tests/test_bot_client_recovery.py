"""Regression coverage for delayed Telegram requests and durable callback replay."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import AnswerCallbackQuery, GetUpdates, SendDocument, SendMessage

from bot.bot_client import make_bot


@pytest.mark.parametrize(('method', 'expected'), [
    (SendMessage(chat_id=1, text='test'), 10),
    (AnswerCallbackQuery(callback_query_id='test'), 3),
    (GetUpdates(timeout=30), None),
    (SendDocument(chat_id=1, document='file-id'), None),
])
def test_interactive_timeout_preserves_polling_and_uploads(monkeypatch, method, expected):
    request = AsyncMock(return_value=True)
    monkeypatch.setattr(AiohttpSession, 'make_request', request)
    bot = make_bot('123456:TEST')
    asyncio.run(bot.session.make_request(bot, method))
    assert request.call_args.kwargs['timeout'] == expected


def test_explicit_timeout_is_preserved(monkeypatch):
    request = AsyncMock(return_value=True)
    monkeypatch.setattr(AiohttpSession, 'make_request', request)
    bot = make_bot('123456:TEST')
    asyncio.run(bot.session.make_request(bot, SendMessage(chat_id=1, text='test'), timeout=25))
    assert request.call_args.kwargs['timeout'] == 25


@pytest.mark.parametrize('reason', ['query is too old and response timeout expired', 'query ID is invalid'])
def test_expired_acknowledgement_does_not_fail_business_event(monkeypatch, reason):
    method = AnswerCallbackQuery(callback_query_id='test')
    request = AsyncMock(side_effect=TelegramBadRequest(method=method, message=reason))
    monkeypatch.setattr(AiohttpSession, 'make_request', request)
    bot = make_bot('123456:TEST')
    assert asyncio.run(bot.session.make_request(bot, method)) is True


def test_other_bad_requests_still_fail(monkeypatch):
    method = SendMessage(chat_id=1, text='test')
    request = AsyncMock(side_effect=TelegramBadRequest(method=method, message='chat not found'))
    monkeypatch.setattr(AiohttpSession, 'make_request', request)
    bot = make_bot('123456:TEST')
    with pytest.raises(TelegramBadRequest):
        asyncio.run(bot.session.make_request(bot, method))


def test_role_replay_completes_after_already_applied_edit(monkeypatch):
    from bot.handlers import common

    monkeypatch.setattr(common, 'select_role', AsyncMock(return_value=None))
    monkeypatch.setattr(common, 'main_menu_for_user', lambda uid: None)
    monkeypatch.setattr(common, 'store', SimpleNamespace(
        clear_customer_active_dialog=lambda uid: None,
        clear_customer_apps_list_mid=lambda uid: None,
        clear_customer_pick_app_mid=lambda uid: None,
    ))
    message = SimpleNamespace(edit_text=AsyncMock(), answer=AsyncMock())
    message.edit_text.side_effect = TelegramBadRequest(
        method=SendMessage(chat_id=1, text='test'), message='message is not modified',
    )
    callback = SimpleNamespace(data='role:manager', from_user=SimpleNamespace(id=1),
                               message=message, answer=AsyncMock(), bot=None)
    asyncio.run(common.pick_role(callback, SimpleNamespace(clear=AsyncMock())))
    message.answer.assert_awaited_once()
    callback.answer.assert_awaited_once()


def test_navigation_cleanup_network_failure_is_optional(monkeypatch):
    from bot import reply_menu
    from aiogram.exceptions import TelegramNetworkError
    from aiogram.methods import DeleteMessage

    monkeypatch.setattr(reply_menu, 'store', SimpleNamespace(
        get_customer_menu_anchor=lambda uid: None,
        customer_finish_plaque_mid={},
    ))
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=1), message_id=10,
        delete=AsyncMock(side_effect=TelegramNetworkError(
            method=DeleteMessage(chat_id=1, message_id=10), message='timeout',
        )),
    )
    asyncio.run(reply_menu.consume_user_nav(message))
    message.delete.assert_awaited_once_with(request_timeout=1)


def test_role_choices_are_sent_before_navigation_cleanup(monkeypatch):
    from bot.handlers import common

    monkeypatch.setattr('bot.staff_access.is_owner', lambda uid: True)
    calls = []

    async def answer(*args, **kwargs):
        calls.append('answer')

    async def cleanup(message):
        calls.append('cleanup')

    monkeypatch.setattr(common, 'consume_user_nav', cleanup)
    message = SimpleNamespace(from_user=SimpleNamespace(id=1), bot=None, answer=answer)
    state = SimpleNamespace(get_data=AsyncMock(return_value={}),
                            get_state=AsyncMock(return_value=None), clear=AsyncMock())
    asyncio.run(common.change_role(message, state))
    assert calls == ['answer', 'cleanup']
