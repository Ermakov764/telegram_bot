"""Manager attendance controls in the Telegram menu."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.formatting import escape_html
from bot.manager_shifts import ShiftError, change_shift, list_shifts
from bot.webapp_auth import is_manager

router = Router(name="manager_shift")
LABELS = {
    "scheduled": "Запланирована", "active": "В работе", "break": "Перерыв",
    "ending": "Передача", "closed": "Завершена", "cancelled": "Отменена", "missed": "Пропущена",
}
ACTIONS = {
    "scheduled": [("start", "Начать смену")],
    "active": [("break", "Перерыв"), ("end", "Закончить работу")],
    "break": [("resume", "Вернуться к работе")],
    "ending": [("close", "Завершить смену")],
}


def shift_screen(manager_id: int) -> tuple[str, InlineKeyboardMarkup]:
    now = datetime.now(timezone.utc)
    shifts = list_shifts(start=now - timedelta(days=7), end=now + timedelta(days=7),
                         manager_id=manager_id)
    pending = [row for row in shifts if row["state"] in ACTIONS]
    pending.sort(key=lambda row: (row["state"] == "scheduled", row["starts_at"]))
    buttons = []
    text = "Смен на ближайшую неделю пока нет."
    if pending:
        row = pending[0]
        zone = ZoneInfo("Europe/Moscow")
        start = datetime.fromisoformat(row["starts_at"]).astimezone(zone)
        end = datetime.fromisoformat(row["ends_at"]).astimezone(zone)
        text = (f"<b>Моя смена · {LABELS[row['state']]}</b>\n"
                f"{start:%d.%m %H:%M} — {end:%d.%m %H:%M} МСК\n"
                f"{escape_html(row['reason'])}")
        actions = ACTIONS[row["state"]]
        if row["state"] == "scheduled" and not (
            datetime.fromisoformat(row["starts_at"]) <= now < datetime.fromisoformat(row["start_deadline"])
        ):
            actions = []
        buttons = [[InlineKeyboardButton(text=label,
                    callback_data=f"shift:{row['id']}:{row['version']}:{action}")]
                   for action, label in actions]
    buttons.append([InlineKeyboardButton(text="Обновить", callback_data="shift:refresh")])
    return text, InlineKeyboardMarkup(inline_keyboard=buttons)


@router.message(F.text == "Моя смена")
async def show_shift(message: Message) -> None:
    if not message.from_user or not is_manager(message.from_user.id):
        return
    try:
        text, keyboard = shift_screen(message.from_user.id)
    except ShiftError as exc:
        await message.answer(exc.message)
        return
    await message.answer(text, reply_markup=keyboard)


@router.callback_query(F.data.startswith("shift:"))
async def shift_callback(callback: CallbackQuery) -> None:
    if not is_manager(callback.from_user.id):
        await callback.answer("Доступ менеджера недоступен", show_alert=True)
        return
    try:
        if callback.data != "shift:refresh":
            _, shift_id, version, action = callback.data.split(":")
            change_shift(shift_id=shift_id, actor_id=callback.from_user.id,
                         action=action, expected_version=int(version))
        text, keyboard = shift_screen(callback.from_user.id)
    except ShiftError as exc:
        await callback.answer(exc.message, show_alert=True)
        return
    except (ValueError, AttributeError):
        await callback.answer("Кнопка устарела. Откройте «Моя смена»", show_alert=True)
        return
    if callback.message:
        try:
            await callback.message.edit_text(text, reply_markup=keyboard)
        except TelegramBadRequest as exc:
            if "message is not modified" not in str(exc):
                raise
    await callback.answer()
