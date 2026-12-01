"""Главное меню с учётом непрочитанных у заказчика."""

from __future__ import annotations

from bot.keyboards import main_menu_kb
from bot.storage import store


def main_menu_for_user(user_id: int):
    role = store.get_role(user_id) or "customer"
    unread = store.customer_unread_total(user_id) if role == "customer" else 0
    return main_menu_kb(role, customer_unread=unread)