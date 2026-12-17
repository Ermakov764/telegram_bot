"""Telegram presentation of the customer acquisition survey."""
import logging
from html import escape

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.acquisition_survey import (
    answer_survey, begin_survey, mark_survey_delivered, pending_survey, undelivered_survey,
)
from bot.role_access import current_role
from bot.staff_access import is_owner

router = Router(name="acquisition_survey")
log = logging.getLogger(__name__)


class SurveyState(StatesGroup):
    other = State()


def survey_keyboard(document):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=label, callback_data=f"acquisition:{index}")]
        for index, label in enumerate([*document["options"], "Другое"])
    ])


async def show_survey(message: Message, *, first_start=True):
    uid = message.from_user.id
    document = begin_survey(uid) if first_start else None
    document = document or undelivered_survey(uid)
    if document:
        try:
            sent = await message.answer(escape(document["question"]), reply_markup=survey_keyboard(document))
        except TelegramAPIError:
            log.warning("Survey delivery failed; retry on the next customer start", exc_info=True)
            return
        mark_survey_delivered(uid, sent.message_id)


async def acknowledge(callback, text=None, *, show_alert=False):
    try:
        await callback.answer(text, show_alert=show_alert)
    except TelegramAPIError:
        # An expired callback or network failure must not roll back a saved response.
        log.warning("Could not acknowledge survey callback", exc_info=True)


async def remove_question(bot, chat_id, message_id):
    try:
        await bot.delete_message(chat_id, message_id)
        return
    except TelegramBadRequest as exc:
        if "message to delete not found" in str(exc).lower():
            return
    except TelegramAPIError:
        log.warning("Could not delete survey message", exc_info=True)
        return
    try:
        await bot.edit_message_text("Спасибо за ответ!", chat_id=chat_id, message_id=message_id, reply_markup=None)
    except TelegramAPIError:
        log.warning("Could not close survey message", exc_info=True)


async def edit_question(message, text, reply_markup):
    try:
        await message.edit_text(text, reply_markup=reply_markup)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            raise


@router.callback_query(F.data.startswith("acquisition:"))
async def choose_answer(callback: CallbackQuery, state: FSMContext):
    uid = callback.from_user.id
    if is_owner(uid) or await current_role(uid) != "customer":
        await acknowledge(callback, "Опрос доступен заказчикам.", show_alert=True)
        return
    if not callback.message or callback.message.chat.id != uid:
        await acknowledge(callback, "Откройте опрос в личном чате с ботом.", show_alert=True)
        return
    document = pending_survey(uid)
    if not document:
        if await state.get_state() == SurveyState.other.state:
            await state.clear()
        await remove_question(callback.bot, callback.message.chat.id, callback.message.message_id)
        await acknowledge(callback, "Опрос уже завершён.")
        return
    if callback.data == "acquisition:back":
        if await state.get_state() == SurveyState.other.state:
            await state.clear()
        await edit_question(callback.message, escape(document["question"]), survey_keyboard(document))
        await acknowledge(callback)
        return
    try:
        index = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await acknowledge(callback, "Некорректный ответ.")
        return
    if not 0 <= index <= len(document["options"]):
        await acknowledge(callback, "Некорректный вариант ответа.")
        return
    if index == len(document["options"]):
        current = await state.get_state()
        if current and current != SurveyState.other.state:
            await acknowledge(callback, "Завершите текущее действие, затем ответьте на опрос.", show_alert=True)
            return
        if current == SurveyState.other.state:
            await acknowledge(callback, "Напишите свой ответ сообщением.")
            return
        await edit_question(
            callback.message,
            escape(document["question"]) + "\n\nНапишите свой ответ (до 1000 символов).",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="Назад к вариантам", callback_data="acquisition:back"),
            ]]),
        )
        await state.set_state(SurveyState.other)
        await state.update_data(survey_message_id=callback.message.message_id, survey_index=index)
    else:
        answer_survey(uid, index)
        if await state.get_state() == SurveyState.other.state:
            await state.clear()
        await remove_question(callback.bot, callback.message.chat.id, callback.message.message_id)
    await acknowledge(callback)


@router.message(SurveyState.other, F.text.in_(
    {"Новая заявка", "Мои заказы", "Мои заявки", "Сообщения", "Написать менеджеру", "Оплата", "Почта", "Сменить роль"},
))
async def leave_survey(message: Message, state: FSMContext):
    await state.clear()
    raise SkipHandler


@router.message(SurveyState.other, F.text, ~F.text.startswith("/"), ~F.text.in_(
    {"Новая заявка", "Мои заказы", "Мои заявки", "Сообщения", "Написать менеджеру", "Оплата", "Почта", "Сменить роль"},
))
async def other_answer(message: Message, state: FSMContext):
    uid = message.from_user.id
    if is_owner(uid) or await current_role(uid) != "customer":
        await state.clear()
        return
    data = await state.get_data()
    if "survey_index" not in data or "survey_message_id" not in data:
        await state.clear()
        await message.answer("Нажмите «Другое» в опросе ещё раз.")
        return
    if not message.text.strip() or len(message.text) > 1000:
        await message.answer("Введите ответ от 1 до 1000 символов.")
        return
    if answer_survey(uid, data["survey_index"], message.text):
        await remove_question(message.bot, message.chat.id, data["survey_message_id"])
    await state.clear()


@router.message(SurveyState.other, ~F.text)
async def unsupported_answer(message: Message):
    await message.answer("Напишите источник текстом или нажмите «Назад к вариантам» под опросом.")
