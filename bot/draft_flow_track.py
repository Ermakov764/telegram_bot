"""Учёт сообщений оформления «Новая заявка» для очистки чата при отмене."""

from __future__ import annotations

from aiogram import Bot
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot.reply_menu import delete_message_ids

_DRAFT_IDS_KEY = "draft_cleanup_ids"


async def draft_track_id(state: FSMContext, message_id: int | None) -> None:
    if not message_id:
        return
    data = await state.get_data()
    ids: list[int] = list(data.get(_DRAFT_IDS_KEY) or [])
    if message_id not in ids:
        ids.append(message_id)
        await state.update_data(**{_DRAFT_IDS_KEY: ids})


async def draft_track_msg(state: FSMContext, message: Message | None) -> None:
    if message:
        await draft_track_id(state, message.message_id)


async def purge_draft_flow_messages(bot: Bot, chat_id: int, state: FSMContext) -> None:
    data = await state.get_data()
    ids: list[int] = list(data.get(_DRAFT_IDS_KEY) or [])
    for key in ("draft_screen_mid", "draft_keyboard_mid"):
        if data.get(key) and data[key] not in ids:
            ids.append(data[key])
    att_mid = data.get("att_step_msg_id")
    if att_mid and att_mid not in ids:
        ids.append(int(att_mid))
    await delete_message_ids(bot, chat_id, ids)
    await state.update_data(
        draft_cleanup_ids=[],
        att_step_msg_id=None,
        draft_screen_mid=None,
        draft_keyboard_mid=None,
    )
