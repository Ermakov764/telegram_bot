"""Telegram presentation of the customer acquisition survey."""
from html import escape

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.acquisition_survey import answer_survey, begin_survey, pending_survey
from bot.role_access import current_role
from bot.staff_access import is_owner

router = Router(name="acquisition_survey")


class SurveyState(StatesGroup):
    other = State()


async def show_survey(message: Message):
    document = begin_survey(message.from_user.id)
    if not document:
        return
    labels = [*document["options"], "Другое"]
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=label, callback_data=f"acquisition:{index}")]
        for index, label in enumerate(labels)
    ])
    await message.answer(escape(document["question"]), reply_markup=keyboard)


async def remove_question(bot, chat_id, message_id):
    try:
        await bot.delete_message(chat_id, message_id)
    except TelegramBadRequest as exc:
        if "message to delete not found" in str(exc).lower():
            return
        await bot.edit_message_text("Спасибо за ответ!", chat_id=chat_id, message_id=message_id, reply_markup=None)


@router.callback_query(F.data.startswith("acquisition:"))
async def choose_answer(callback: CallbackQuery, state: FSMContext):
    uid = callback.from_user.id
    if is_owner(uid) or await current_role(uid) != "customer":
        await callback.answer("Опрос доступен заказчикам.", show_alert=True)
        return
    document = pending_survey(uid)
    try:
        index = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Некорректный ответ.")
        return
    if not document or not 0 <= index <= len(document["options"]):
        await callback.answer("Ответ уже сохранён.")
        return
    if index == len(document["options"]):
        current = await state.get_state()
        if current and current != SurveyState.other.state:
            await callback.answer("Завершите текущее действие, затем ответьте на опрос.", show_alert=True)
            return
        await state.set_state(SurveyState.other)
        await state.update_data(survey_message_id=callback.message.message_id, survey_index=index)
        await callback.message.edit_text(
            escape(document["question"]) + "\n\nНапишите свой ответ (до 1000 символов).",
            reply_markup=callback.message.reply_markup,
        )
    else:
        answer_survey(uid, index)
        if await state.get_state() == SurveyState.other.state:
            await state.clear()
        await remove_question(callback.bot, callback.message.chat.id, callback.message.message_id)
    await callback.answer()


@router.message(SurveyState.other, F.text.in_(
    {"Новая заявка", "Мои заказы", "Оплата", "Почта", "Сменить роль"},
))
async def leave_survey(message: Message, state: FSMContext):
    await state.clear()
    raise SkipHandler


@router.message(SurveyState.other, F.text, ~F.text.startswith("/"), ~F.text.in_(
    {"Новая заявка", "Мои заказы", "Оплата", "Почта", "Сменить роль"},
))
async def other_answer(message: Message, state: FSMContext):
    uid = message.from_user.id
    if is_owner(uid) or await current_role(uid) != "customer":
        await state.clear()
        return
    data = await state.get_data()
    if not message.text.strip() or len(message.text) > 1000:
        await message.answer("Введите ответ от 1 до 1000 символов.")
        return
    if answer_survey(uid, data["survey_index"], message.text):
        await remove_question(message.bot, message.chat.id, data["survey_message_id"])
    await state.clear()
