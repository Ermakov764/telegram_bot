"""Режим диалога заказчика по одной заявке."""

from __future__ import annotations

from aiogram.types import Message

from bot.customer_dialogue import customer_chat_thread_block, customer_thread_summary
from bot.formatting import escape_html, status_label


def customer_chat_screen(application_id: str, app) -> str:
    thread = customer_chat_thread_block(application_id, preview_manager=True)
    return (
        f"💬 <b>Диалог</b> · <code>{application_id[:8]}</code>\n"
        f"{escape_html(app.work_type_name)} — {escape_html(app.topic[:70])}\n"
        f"Статус: <b>{status_label(app.status)}</b>\n\n"
        f"<i>Текст, файлы (📎) и фото — до 10 в альбоме. "
        f"Без голосовых и кружков. «🏁 Выйти» — в карточку заявки.</i>\n\n"
        f"{thread}"
    )


def customer_chat_screen_compact(application_id: str, app) -> str:
    """Обновление карточки без повторения инструкций."""
    return (
        f"💬 <b>Диалог</b> · <code>{application_id[:8]}</code>\n"
        f"{escape_html(app.work_type_name)} — "
        f"{escape_html(app.topic[:50])}\n"
        f"Статус: <b>{status_label(app.status)}</b>\n"
        f"{customer_thread_summary(application_id)}"
    )