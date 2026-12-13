"""Форматирование текста для Telegram (HTML)."""

from __future__ import annotations

from datetime import datetime

from bot.status_catalog import ORDER_STATUS_RU, STATUS_RU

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
        "quote_sent": "Проверьте цену и график платежей и нажмите «Принять цену».",
        "needs_materials": "Менеджер запросил материалы — приложите их и отправьте заявку снова.",
        "awaiting_requisites": "Цена принята. Ожидайте реквизиты от менеджера.",
        "awaiting_payment": (
            "Согласована цена — нажмите «💳 Оплатить» (реквизиты, чек, отправка). "
            "Без Mini App: «Я оплатил» в карточке. Менеджер проверит перевод."
        ),
        "payment_verification": (
            "Чек на проверке у менеджера. Повторно отправлять оплату не нужно — "
            "дождитесь подтверждения или сообщения об отклонении."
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
