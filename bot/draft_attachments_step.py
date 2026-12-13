"""UI шага вложений: одно сообщение (edit), пачка файлов."""

from __future__ import annotations

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot.application_attachments import (
    attachments_kb,
    attachments_step_text,
    draft_attachments_limit,
    draft_limit_overflow_note,
    try_add_draft_attachment,
)
from bot.customer_messaging import telegram_message_payload
from bot.draft_flow_track import draft_track_msg
from bot.media_group_buffer import schedule_media_group
from bot.storage import store


async def dismiss_attachments_prompt(bot: Bot, chat_id: int, state: FSMContext) -> None:
    data = await state.get_data()
    mid = data.get("att_step_msg_id")
    if not mid:
        return
    try:
        await bot.delete_message(chat_id, mid)
    except TelegramBadRequest:
        try:
            await bot.edit_message_reply_markup(
                chat_id=chat_id, message_id=mid, reply_markup=None
            )
        except TelegramBadRequest:
            pass
    await state.update_data(att_step_msg_id=None)


async def refresh_attachments_prompt(
    bot: Bot,
    *,
    chat_id: int,
    state: FSMContext,
    app_id: str,
    footnote: str = "",
    move_to_bottom: bool = False,
) -> None:
    from bot.draft_wizard import render
    from bot.states import NewApplication

    app = store.applications.get(app_id)
    if (
        not app
        or app.status != "draft"
        or await state.get_state() != NewApplication.attachments.state
    ):
        return
    target = Message(message_id=0, date=0, chat={"id": chat_id, "type": "private"}).as_(
        bot
    )
    mid = await render(
        target,
        state,
        attachments_step_text(app, footnote=footnote),
        attachments_kb(app),
        move=move_to_bottom,
    )
    await state.update_data(att_step_msg_id=mid)


async def send_attachments_prompt(
    message: Message, state: FSMContext, app_id: str
) -> None:
    await refresh_attachments_prompt(
        message.bot, chat_id=message.chat.id, state=state, app_id=app_id
    )


def ingest_one_attachment(app_id: str, message: Message) -> tuple[bool, str]:
    text, doc, photo = telegram_message_payload(message)
    if text and not doc and not photo:
        return False, ""
    if not doc and not photo:
        return False, ""
    return try_add_draft_attachment(app_id, document=doc, photo=photo)


async def process_attachment_batch(
    messages: list[Message], state: FSMContext, *, expected_app_id: str | None = None
) -> None:
    data = await state.get_data()
    app_id = data.get("app_id", "")
    if not app_id or (expected_app_id and app_id != expected_app_id):
        return
    app = store.applications.get(app_id)
    if not app or app.status != "draft":
        return
    chat_id = messages[0].chat.id
    added = 0
    rejected = 0
    last_err = ""
    for i, msg in enumerate(messages):
        await draft_track_msg(state, msg)
        app = store.applications.get(app_id)
        limit = draft_attachments_limit()
        if not app or len(app.draft_attachments) >= limit:
            rejected = len(messages) - i
            break
        ok, reply = ingest_one_attachment(app_id, msg)
        if ok:
            added += 1
        elif reply:
            last_err = reply
    footnote = ""
    if rejected:
        footnote = draft_limit_overflow_note(rejected=rejected, accepted_in_batch=added)
        await state.update_data(att_overflow_note=footnote)
    elif last_err:
        footnote = last_err
    await refresh_attachments_prompt(
        messages[-1].bot,
        chat_id=chat_id,
        state=state,
        app_id=app_id,
        footnote=footnote,
        move_to_bottom=True,
    )


async def schedule_draft_attachment_album(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    app_id = data.get("app_id")
    await draft_track_msg(state, message)
    pending = set(data.get("draft_pending_albums") or [])
    pending.add(message.media_group_id)
    await state.update_data(draft_pending_albums=list(pending))

    async def receive(batch):
        try:
            await process_attachment_batch(batch, state, expected_app_id=app_id)
        finally:
            current = await state.get_data()
            if current.get("app_id") == app_id:
                pending = set(current.get("draft_pending_albums") or [])
                pending.discard(message.media_group_id)
                await state.update_data(draft_pending_albums=list(pending))

    schedule_media_group(message, receive)
