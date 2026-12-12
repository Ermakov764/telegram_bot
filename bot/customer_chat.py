"""Контекст переписки заказчика по выбранной работе."""

from bot.formatting import escape_html


def customer_chat_screen(application_id: str, app) -> str:
    number = escape_html(str(app.customer_number or application_id[:8]))
    return (
        f"<b>Переписка по работе {number}</b>\n"
        f"{escape_html(app.work_type_name)} — {escape_html(app.topic[:100])}\n\n"
        "Напишите сообщение или прикрепите файл. Менеджер получит его по этой работе."
    )


def customer_chat_screen_compact(application_id: str, app) -> str:
    return customer_chat_screen(application_id, app)
