"""Shared dependencies for manager HTTP routers."""
from __future__ import annotations

from fastapi import HTTPException, Request

from bot import manager_panel as panel
from bot.storage import store


async def manager_user(request: Request):
    from bot.webapp_dependencies import get_webapp_user

    return await get_webapp_user(request)


def application(app_id: str):
    app = store.applications.get(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    return app


def check_version(request: Request, app) -> None:
    if request.headers.get("if-match") != str(panel.revision(store, app)):
        raise HTTPException(
            409,
            "Запись изменилась. Обновите карточку перед повтором",
        )


def touch_panel_feed() -> None:
    panel.bump_panel_sequence()
