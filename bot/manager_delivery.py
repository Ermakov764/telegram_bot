"""Куда слать менеджерам: форум vs личка бота (без дублирования)."""

from __future__ import annotations

from bot.config import settings
from bot.forum_topics import forum_enabled


def manager_forum_workspace() -> bool:
    """Основное рабочее место менеджера — супергруппа с темами."""
    return forum_enabled()


def mirror_customer_text_to_manager_dm() -> bool:
    """Текст клиента в ЛС менеджерам. При форуме — только тема заявки."""
    return not manager_forum_workspace()


def mirror_customer_files_to_manager_dm() -> bool:
    """Файлы клиента в ЛС: по умолчанию только форум; опция CUSTOMER_MIRROR_FILES_TO_MANAGER_DM."""
    if settings.customer_mirror_files_to_manager_dm:
        return True
    return not manager_forum_workspace()


def mirror_operational_event_to_manager_dm() -> bool:
    """
    События (новая заявка, правка, «я оплатил») в ЛС.
    При форуме — топик «Общее», без дубля в личку.
    """
    return not manager_forum_workspace()