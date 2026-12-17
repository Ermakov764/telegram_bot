"""Проверка Telegram WebApp initData."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from aiogram.utils.web_app import safe_parse_webapp_init_data
from starlette.requests import Request

from bot.config import settings
from bot import storage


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
    from bot.role_sessions import authorization_is_current

    if not authorization_is_current(parsed.user.id, auth_date):
        return None
    return WebAppUser(
        telegram_id=parsed.user.id,
        username=parsed.user.username,
    )


def is_manager(user_id: int) -> bool:
    from bot.staff_access import is_owner

    return storage.store.get_role(user_id) == "manager" and (is_owner(user_id) or user_id in settings.manager_ids())


def is_executor(user_id: int) -> bool:
    from bot.staff_access import is_owner

    return storage.store.get_role(user_id) == "executor" and (is_owner(user_id) or user_id in settings.executor_ids())


def is_customer(user_id: int) -> bool:
    return storage.store.get_role(user_id) == "customer"


def is_administration(user_id: int) -> bool:
    from bot.staff_access import is_owner

    if is_owner(user_id):
        return True
    role = storage.store.get_role(user_id)
    if role == "administrator":
        from bot.manager_workspace_api import administrator_ids

        from bot.staff_access import is_owner

        return is_owner(user_id) or user_id in administrator_ids()
    if role == "superuser":
        from bot.staff_access import is_owner

        return is_owner(user_id)
    return False


def dev_admin_from_headers(headers: dict[str, str]) -> WebAppUser | None:
    if not settings.dev_bypass_enabled:
        return None
    raw = headers.get("x-dev-admin-id", "").strip()
    if not raw.isdigit():
        return None
    uid = int(raw)
    if not is_administration(uid):
        return None
    return WebAppUser(telegram_id=uid, username="dev-admin")


def dev_user_from_headers(headers: dict[str, str]) -> WebAppUser | None:
    if not settings.dev_bypass_enabled:
        return None
    raw = headers.get("x-dev-manager-id", "").strip()
    if not raw.isdigit():
        return None
    uid = int(raw)
    if not is_manager(uid):
        return None
    return WebAppUser(telegram_id=uid, username="dev")


def dev_customer_from_headers(headers: dict[str, str]) -> WebAppUser | None:
    if not settings.dev_bypass_enabled:
        return None
    raw = headers.get("x-dev-customer-id", "").strip()
    if not raw.isdigit():
        return None
    uid = int(raw)
    if not is_customer(uid):
        return None
    return WebAppUser(telegram_id=uid, username="dev")


def init_data_from_request(request: Request) -> str | None:
    from bot.config import settings

    auth = (request.headers.get("Authorization") or "").strip()
    if auth.lower().startswith("tma "):
        raw = auth[4:].strip()
        if raw:
            return raw
    header = request.headers.get("X-Telegram-Init-Data") or request.headers.get("x-telegram-init-data")
    if header:
        return header
    if settings.webapp_production and request.query_params.get("tgWebAppData"):
        return None
    return request.query_params.get("tgWebAppData")
