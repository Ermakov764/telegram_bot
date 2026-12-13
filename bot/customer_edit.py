"""Редактирование заявки заказчиком (статус awaiting_price)."""

from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.storage import store
from bot.work_types import WORK_TYPES

_WT_PARTS = {code: needs for code, _, needs in WORK_TYPES}


def work_type_needs_parts(code: str) -> bool:
    return bool(_WT_PARTS.get(code))


def customer_edit_menu_text(app_id: str) -> str:
    app = store.applications.get(app_id)
    if not app:
        return "Заявка не найдена."
    parts = f"\nЧастей: {app.parts_count}" if app.parts_count and work_type_needs_parts(app.work_type_code) else ""
    return (
        "✏️ <b>Редактирование заявки</b>\n"
        f"<code>{app.id[:8]}</code> · пока статус «ждёт цену».\n\n"
        f"• Услуга: {app.work_type_name}\n"
        f"• Тема: {app.topic}\n"
        f"• Описание: {app.description[:200]}"
        f"{'…' if len(app.description) > 200 else ''}"
        f"{parts}\n\n"
        "Выберите поле:"
    )


def customer_edit_menu_kb(app_id: str) -> InlineKeyboardMarkup:
    p = app_id[:8]
    app = store.applications.get(app_id)
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text="Тема", callback_data=f"cust:editfld:topic:{p}"
            ),
            InlineKeyboardButton(
                text="Описание", callback_data=f"cust:editfld:desc:{p}"
            ),
        ],
        [
            InlineKeyboardButton(
                text="Вид работы", callback_data=f"cust:editfld:wt:{p}"
            ),
        ],
    ]
    if app and work_type_needs_parts(app.work_type_code):
        rows.append(
            [
                InlineKeyboardButton(
                    text="Части", callback_data=f"cust:editfld:parts:{p}"
                )
            ]
        )
    rows.append(
        [InlineKeyboardButton(text="← К заявке", callback_data=f"cust:open:{p}")]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)