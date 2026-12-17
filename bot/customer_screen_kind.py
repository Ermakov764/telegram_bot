"""Определение экрана заказчика по plain text (Telegram message.text без HTML)."""

from __future__ import annotations


def message_is_customer_apps_list(text: str | None) -> bool:
    if not text:
        return False
    return (
        text.startswith("Сообщения")
        or text.startswith("Почта")
        or "Активные заявки" in text
        or "Закрытые заказы" in text
        or "Закрытые заявки" in text
        or "Нет заявок в закрытых." in text
        or "Нет активных." in text
        or ("Выберите:" in text and "Стр." in text)
    )


def message_is_customer_history(text: str | None) -> bool:
    if not text:
        return False
    return (text.startswith("📜") and "Переписка" in text) or text.startswith("Переписка")


def message_is_customer_application_card(text: str | None) -> bool:
    if not text:
        return False
    return text.startswith(("📋", "Работа "))


def message_is_customer_chat_panel(text: str | None) -> bool:
    if not text:
        return False
    return (text.startswith("💬") and "Диалог" in text) or text.startswith("Переписка по работе")


def message_is_customer_edit_menu(text: str | None) -> bool:
    if not text:
        return False
    return "Редактирование заявки" in text


def message_is_customer_notify(text: str | None) -> bool:
    if not text:
        return False
    return ("📬" in text and "Заявка" in text) or text.startswith("Сообщение по работе")


def message_is_customer_pick_app(text: str | None) -> bool:
    if not text:
        return False
    return (
        "По какой заявке вопрос" in text
        or "Сначала выберите заявку" in text
        or "Несколько активных заявок" in text
    )


def message_replaceable_nav_screen(text: str | None) -> bool:
    return bool(
        text
        and (
            message_is_customer_application_card(text)
            or message_is_customer_history(text)
            or message_is_customer_apps_list(text)
            or message_is_customer_chat_panel(text)
            or message_is_customer_edit_menu(text)
            or message_is_customer_pick_app(text)
        )
    )