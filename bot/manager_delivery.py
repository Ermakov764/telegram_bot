"""Адресная доставка событий менеджерам в личные сообщения."""

from __future__ import annotations

from collections.abc import Iterable

from bot.config import settings


def _clean_recipients(
    manager_ids: Iterable[int | None], *, exclude: Iterable[int] = ()
) -> list[int]:
    excluded = {int(value) for value in exclude if value is not None}
    return sorted(
        {
            int(value)
            for value in manager_ids
            if value is not None and int(value) not in excluded
        }
    )


def manager_recipients_for_application(app, *, exclude: Iterable[int] = ()) -> list[int]:
    """Ответственный менеджер; для свободной заявки — все действующие менеджеры."""
    from bot.storage import store

    owner = store.application_claimed_by(app.id)
    manager_ids = {owner} if owner else set(settings.manager_ids())
    return _clean_recipients(
        manager_ids, exclude={app.customer_telegram_id, *exclude}
    )


def manager_recipients_for_order(order, *, exclude: Iterable[int] = ()) -> list[int]:
    """Ответственный менеджер заказа; если его нет — все действующие менеджеры."""
    from bot.storage import store

    owner = store.order_claimed_by(order.id)
    manager_ids = {owner} if owner else set(settings.manager_ids())
    return _clean_recipients(
        manager_ids, exclude={order.customer_telegram_id, *exclude}
    )