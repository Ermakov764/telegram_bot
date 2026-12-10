"""Проверки перед запуском Mini App в продакшене."""

from __future__ import annotations

import logging
from urllib.parse import urlparse

from bot.config import settings

log = logging.getLogger(__name__)


def validate_production_settings() -> None:
    if not settings.webapp_production:
        return
    problems: list[str] = []
    if settings.webapp_dev_bypass:
        problems.append("WEBAPP_DEV_BYPASS должен быть 0 в продакшене")
    if not settings.bot_token:
        problems.append("Не задан BOT_TOKEN")
    pub = (settings.webapp_public_url or "").strip()
    if not pub.startswith("https://"):
        problems.append("WEBAPP_PUBLIC_URL должен быть HTTPS без завершающего /")
    elif not settings.manager_ids():
        problems.append("Назначьте действующего менеджера в CRM или MANAGER_TELEGRAM_IDS")
    parsed = urlparse(pub) if pub else None
    if parsed and parsed.path not in ("", "/"):
        problems.append("WEBAPP_PUBLIC_URL укажите корнем домена туннеля (без пути)")
    if problems:
        raise RuntimeError("Продакшен Mini App: " + "; ".join(problems))
    log.info("WEBAPP_PRODUCTION=1: dev-bypass отключён, панель только через Telegram initData")


def cors_allow_origins() -> list[str]:
    if settings.webapp_production:
        pub = (settings.webapp_public_url or "").strip().rstrip("/")
        if pub:
            return [pub]
    return ["*"]
