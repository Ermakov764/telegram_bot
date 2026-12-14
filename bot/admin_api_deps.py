"""Shared FastAPI dependencies for administrator panels."""

from __future__ import annotations

from fastapi import HTTPException, Request

from bot.webapp_auth import WebAppUser, is_administration, parse_init_data


async def admin_user(request: Request) -> WebAppUser:
    """Authenticate an administrator from initData or the dev headers."""

    from bot.webapp_auth import dev_admin_from_headers

    dev = dev_admin_from_headers(dict(request.headers))
    if dev:
        return dev
    from bot.webapp_auth import init_data_from_request as _init_data_from_request

    init_data = _init_data_from_request(request)
    if not init_data:
        raise HTTPException(401, "Нет initData — откройте панель из бота.")
    user = parse_init_data(init_data)
    if not user:
        raise HTTPException(401, "initData не прошёл проверку.")
    if not is_administration(user.telegram_id):
        raise HTTPException(403, "Доступ только для администратора.")
    return user
