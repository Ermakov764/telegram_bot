"""Главное меню с учётом непрочитанных у заказчика."""

from __future__ import annotations

from bot.keyboards import main_menu_kb
from bot.storage import store


async def update_panel_menu(bot, user_id: int, role: str) -> None:
    """Use Telegram's authenticated, single-click menu-button launch mode."""
    from aiogram.types import MenuButtonCommands, MenuButtonWebApp, WebAppInfo
    from bot.config import settings

    if bot is None:
        return
    public_url = (settings.webapp_public_url or "").strip().rstrip("/")
    paths = {"manager": "", "administrator": "/admin", "superuser": "/owner", "executor": "/executor/payments"}
    button = MenuButtonCommands()
    if public_url and role in paths:
        labels = {"manager": "Панель", "administrator": "Админ-панель", "superuser": "Кабинет владельца", "executor": "Мои выплаты"}
        button = MenuButtonWebApp(text=labels[role], web_app=WebAppInfo(url=public_url + paths[role]))
    await bot.set_chat_menu_button(chat_id=user_id, menu_button=button)


def main_menu_for_user(user_id: int):
    from bot.staff_access import is_owner

    role = store.get_role(user_id) or "customer"
    unread = store.customer_unread_total(user_id) if role == "customer" else 0
    offers = len(store.executor_unseen_offers(user_id)) if role == "executor" else 0
    messages = len(store.executor_unread_messages(user_id)) if role == "executor" else 0
    pending = role == "customer" and any(o.customer_telegram_id == user_id and o.status == "delivered" and not any(d.get("status") == "open" for d in o.disputes) for o in store.orders.values())
    from bot.webapp_auth import is_administration

    return main_menu_kb(
        role,
        can_switch_role=is_owner(user_id),
        customer_unread=unread,
        customer_review_pending=pending,
        executor_offers=offers,
        executor_unread=messages,
        executor_paused=user_id in store.executor_paused,
        admin_panel=is_administration(user_id),
    )
