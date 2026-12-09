"""Проверка Telegram WebApp initData."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from aiogram.utils.web_app import safe_parse_webapp_init_data

from bot.config import settings
from bot.storage import store


@dataclass
class WebAppUser:
    telegram_id: int
    username: str | None


def parse_init_data(init_data: str | None) -> WebAppUser | None:
    if not init_data or not settings.bot_token:
        return None
    try:
        parsed = safe_parse_webapp_init_data(settings.bot_token, init_data)
    except (ValueError, TypeError):
        return None
    now = datetime.now(timezone.utc)
    if not parsed.user or not parsed.auth_date:
        return None
    auth_date = parsed.auth_date
    if auth_date.tzinfo is None:
        auth_date = auth_date.replace(tzinfo=timezone.utc)
    if auth_date > now + timedelta(minutes=5) or now - auth_date > timedelta(hours=24):
        return None
    return WebAppUser(
        telegram_id=parsed.user.id,
        username=parsed.user.username,
    )


def is_manager(user_id: int) -> bool:
    configured = settings.manager_ids()
    if configured:
        return user_id in configured
    if store.get_role(user_id) == "manager":
        return True
    return user_id in settings.manager_ids()


def is_customer(user_id: int) -> bool:
    return store.get_role(user_id) == "customer"


def dev_admin_from_headers(headers: dict[str, str]) -> WebAppUser | None:
    if settings.webapp_production or not settings.webapp_dev_bypass:
        return None
    raw = headers.get("x-dev-admin-id", "").strip()
    if not raw.isdigit():
        return None
    from bot.manager_workspace_api import admin_ids

    uid = int(raw)
    if uid not in admin_ids():
        return None
    return WebAppUser(telegram_id=uid, username="dev-admin")


def dev_user_from_headers(headers: dict[str, str]) -> WebAppUser | None:
    if settings.webapp_production or not settings.webapp_dev_bypass:
        return None
    raw = headers.get("x-dev-manager-id", "").strip()
    if not raw.isdigit():
        return None
    uid = int(raw)
    if not is_manager(uid):
        return None
    return WebAppUser(telegram_id=uid, username="dev")


def dev_customer_from_headers(headers: dict[str, str]) -> WebAppUser | None:
    if settings.webapp_production or not settings.webapp_dev_bypass:
        return None
    raw = headers.get("x-dev-customer-id", "").strip()
    if not raw.isdigit():
        return None
    uid = int(raw)
    if store.get_role(uid) == "manager" and uid in settings.manager_ids():
        return None
    return WebAppUser(telegram_id=uid, username="dev")
