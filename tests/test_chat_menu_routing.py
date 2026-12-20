import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import Chat, Message, User

from bot.handlers import executor, manager
from bot.keyboards import customer_chat_room_kb, manager_chat_room_kb
from bot.executor_notify import active_executor_sessions


def incoming(text):
    return Message(message_id=7, date=datetime.now(timezone.utc),
                   chat=Chat(id=12, type="private"),
                   from_user=User(id=12, first_name="Test", is_bot=False), text=text)


def state_context():
    return FSMContext(MemoryStorage(), StorageKey(bot_id=1, chat_id=12, user_id=12))


@pytest.mark.parametrize("label", [customer_chat_room_kb().keyboard[-1][0].text,
                                  "🏁 Выйти из диалога", "🏁 Закрыть чат"])
def test_executor_exit_is_navigation_and_clears_session(monkeypatch, label):
    state = state_context()
    answer = AsyncMock()
    monkeypatch.setattr(Message, "answer", answer)
    monkeypatch.setattr(executor, "main_menu_for_user", Mock(return_value=None))
    store = SimpleNamespace(add_executor_message=Mock())
    monkeypatch.setattr(executor, "store", store)

    async def scenario():
        active_executor_sessions.add(12)
        await state.set_state(executor.ExecutorChat.active)
        await state.update_data(executor_order_id="order", executor_panel_id=99)
        await executor.router.propagate_event("message", incoming(label), state=state,
                                             raw_state=executor.ExecutorChat.active.state)
        assert await state.get_state() is None
        assert await state.get_data() == {}
        assert 12 not in active_executor_sessions

    asyncio.run(scenario())
    store.add_executor_message.assert_not_called()
    assert answer.await_args.args[0] == "Диалог завершён."
    executor.main_menu_for_user.assert_called_once_with(12)


def test_history_button_displays_history_without_forwarding(monkeypatch):
    state = state_context()
    panel = incoming("history")
    order = SimpleNamespace(id="order", executor_notice_message_id=None)
    monkeypatch.setattr(executor, "_executor_order", lambda uid, order_id: order)
    monkeypatch.setattr(Message, "answer", AsyncMock(return_value=panel))
    store = SimpleNamespace(executor_conversation_for=Mock(return_value=[]),
                            mark_executor_messages_read=Mock(), executor_unread_messages=Mock(return_value=[]),
                            add_executor_message=Mock())
    monkeypatch.setattr(executor, "store", store)
    monkeypatch.setattr("bot.executor_dialogue.history_page", lambda *args: ("История", None, []))

    async def scenario():
        await state.set_state(executor.ExecutorChat.active)
        await state.update_data(executor_order_id="order")
        await executor.router.propagate_event("message", incoming(customer_chat_room_kb().keyboard[0][0].text),
                                             state=state, raw_state=executor.ExecutorChat.active.state)
        assert await state.get_state() == executor.ExecutorChat.active.state
        assert (await state.get_data())["executor_panel_id"] == panel.message_id

    asyncio.run(scenario())
    store.add_executor_message.assert_not_called()
    store.mark_executor_messages_read.assert_called_once_with(12, "order", set())


def test_manager_exit_button_matches_its_keyboard(monkeypatch):
    state = state_context()
    monkeypatch.setattr(Message, "answer", AsyncMock())
    monkeypatch.setattr(manager, "main_menu_for_user", Mock(return_value=None))
    deliver = AsyncMock()
    monkeypatch.setattr(manager, "deliver_to_customer", deliver)

    async def scenario():
        await state.set_state(manager.ManagerChatRoom.active)
        await manager.router.propagate_event("message", incoming(manager_chat_room_kb().keyboard[0][0].text),
                                            state=state, raw_state=manager.ManagerChatRoom.active.state, bot=Mock())
        assert await state.get_state() is None

    asyncio.run(scenario())
    deliver.assert_not_awaited()
