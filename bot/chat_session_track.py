"""Сообщения в чате Telegram во время «Диалог с менеджером» — убираем при выходе."""

from __future__ import annotations

from aiogram import Bot
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot.reply_menu import delete_message_ids

_CHAT_IDS_KEY = "chat_session_cleanup_ids"


async def chat_track_id(state: FSMContext, message_id: int | None) -> None:
    if not message_id:
        return
    data = await state.get_data()
    ids: list[int] = list(data.get(_CHAT_IDS_KEY) or [])
    if message_id not in ids:
        ids.append(message_id)
        await state.update_data(chat_session_cleanup_ids=ids)


async def chat_track_msg(state: FSMContext, message: Message | None) -> None:
    if message:
        await chat_track_id(state, message.message_id)


async def purge_chat_session_messages(
    bot: Bot, chat_id: int, state: FSMContext
) -> None:
    data = await state.get_data()
    ids: list[int] = list(data.get(_CHAT_IDS_KEY) or [])
    await delete_message_ids(bot, chat_id, ids)
    await state.update_data(chat_session_cleanup_ids=[])