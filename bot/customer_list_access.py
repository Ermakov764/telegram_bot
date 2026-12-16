"""Customer application and order lists, dual-mode.

Split mode reads the lists through ``CRMClient``; legacy mode uses the in-process store.
The helpers reconstruct ``ApplicationDraft``/``OrderDraft`` objects so the existing
rendering code keeps working unchanged.
"""
from __future__ import annotations

from dataclasses import fields as dc_fields

from bot.domain_models import ApplicationDraft, OrderDraft
from bot.domain_statuses import TERMINAL_STATUSES
from bot.role_access import split_mode


def _app_from_payload(payload: dict) -> ApplicationDraft:
    names = {f.name for f in dc_fields(ApplicationDraft)}
    return ApplicationDraft(**{k: v for k, v in payload.items() if k in names})


def _order_from_payload(payload: dict) -> OrderDraft:
    names = {f.name for f in dc_fields(OrderDraft)}
    return OrderDraft(**{k: v for k, v in payload.items() if k in names})


async def list_applications(user_id: int) -> list[ApplicationDraft]:
    if split_mode():
        from bot.crm_client import get_client

        return [_app_from_payload(p) for p in await get_client().list_applications(user_id)]
    from bot.storage import store

    return store.customer_applications(user_id)


async def list_orders(user_id: int) -> list[OrderDraft]:
    if split_mode():
        from bot.crm_client import get_client

        return [_order_from_payload(p) for p in await get_client().list_orders(user_id)]
    from bot.storage import store

    return store.customer_orders(user_id)


async def list_active_apps(user_id: int) -> list[ApplicationDraft]:
    if split_mode():
        apps = await list_applications(user_id)
        return [a for a in apps if a.status != "draft" and a.status not in TERMINAL_STATUSES]
    from bot.storage import store

    return store.customer_apps_active(user_id)


async def list_unread_apps(user_id: int) -> list[ApplicationDraft]:
    if split_mode():
        apps = [a for a in await list_applications(user_id) if a.customer_unread_manager > 0]
        return sorted(apps, key=lambda a: a.customer_unread_manager, reverse=True)
    from bot.storage import store

    return store.customer_apps_with_unread(user_id)


async def unread_total(user_id: int) -> int:
    if split_mode():
        return sum(a.customer_unread_manager for a in await list_applications(user_id))
    from bot.storage import store

    return store.customer_unread_total(user_id)


async def list_active_orders(user_id: int) -> list[OrderDraft]:
    if split_mode():
        return [o for o in await list_orders(user_id) if o.status not in TERMINAL_STATUSES]
    from bot.storage import store

    return store.customer_orders_active(user_id)


async def list_archive_orders(user_id: int) -> list[OrderDraft]:
    if split_mode():
        return [o for o in await list_orders(user_id) if o.status in TERMINAL_STATUSES]
    from bot.storage import store

    return store.customer_orders_archive(user_id)


async def order_for_application(user_id: int, app_id: str) -> OrderDraft | None:
    if split_mode():
        for order in await list_orders(user_id):
            if order.application_id == app_id:
                return order
        return None
    from bot.storage import store

    return store.order_for_application(app_id)

