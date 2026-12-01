"""Форматирование текста для Telegram (HTML)."""

from __future__ import annotations

from datetime import datetime

STATUS_RU = {
    "draft": "черновик",
    "awaiting_price": "ждёт цену",
    "awaiting_payment": "ждёт оплату",
    "in_progress": "оплата подтверждена",
    "closed": "закрыта",
    "cancelled": "отменена",
}

ORDER_STATUS_RU = {
    "awaiting_executor": "ждёт исполнителя",
    "in_progress": "в работе",
    "quality_review": "на проверке",
    "delivered": "выдан",
    "closed": "закрыт",
    "cancelled": "отменён",
}


def short_time(iso: str) -> str:
    if not iso:
        return ""
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return dt.strftime("%d.%m %H:%M")
    except ValueError:
        return ""


def status_label(status: str) -> str:
    return STATUS_RU.get(status, status)


def order_status_label(status: str) -> str:
    return ORDER_STATUS_RU.get(status, status)


def status_next_step(status: str) -> str:
    """Подсказка заказчику: что происходит и что делать."""
    hints = {
        "draft": "Завершите оформление и отправьте заявку менеджеру.",
        "awaiting_price": (
            "Менеджер согласует цену — пришлём уведомление. "
            "Пока цены нет, заявку можно уточнить кнопкой «✏️ Редактировать». "
            "Вопросы — «Диалог с менеджером»."
        ),
        "awaiting_payment": (
            "Согласована цена — оплатите по реквизитам, затем нажмите «Я оплатил» "
            "и приложите чек. "
            "Менеджер проверит и откроет работу."
        ),
        "in_progress": (
            "Оплата подтверждена — заявка в работе. Вопросы — «Диалог с менеджером»."
        ),
        "closed": "Заявка закрыта. Новый заказ — «Новая заявка».",
        "cancelled": "Заявка отменена. Можно создать новую.",
    }
    return hints.get(status, "Следите за уведомлениями и статусом в карточке.")


def escape_html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
