"""Role lookup and selection for the Telegram Service.

Split mode (``CRM_API_BASE_URL`` set) reads and writes roles through the CRM internal
API; the CRM is the authority on whether a role is allowed. Legacy single-process mode
keeps roles in the in-process store. Handlers use these helpers so the migration off
``bot.storage`` happens once here.
"""
from __future__ import annotations

from bot.config import settings


def split_mode() -> bool:
    return bool((settings.crm_api_base_url or "").strip())


def role_allowed(user_id: int, role: str) -> bool:
    if role == "customer":
        return True
    if role == "executor":
        return user_id in settings.executor_ids()
    if role == "manager":
        return user_id in settings.manager_ids()
    if role == "administrator":
        from bot.manager_workspace_api import administrator_ids

        return user_id in administrator_ids()
    if role == "superuser":
        from bot.staff_access import is_owner

        return is_owner(user_id)
    return False


async def current_role(user_id: int) -> str | None:
    if split_mode():
        from bot.crm_client import get_client

        try:
            data = await get_client().identity(user_id)
        except Exception:
            return None
        return data.get("role") or None
    from bot.storage import store

    return store.get_role(user_id)


async def select_role(user_id: int, role: str) -> str | None:
    """Select ``role`` for ``user_id``. Returns an error message, or ``None`` on success."""
    if split_mode():
        from bot.crm_client import CRMError, get_client

        try:
            await get_client().select_role(user_id, role)
        except CRMError as exc:
            return exc.message or "Роль недоступна для вашего аккаунта"
        except Exception:
            return "Сервис временно недоступен. Повторите позже."
        return None
    from bot.storage import store

    current = store.get_role(user_id)
    if not role_allowed(user_id, role):
        return "Режим недоступен для вашего аккаунта."
    if (
        current and role_allowed(user_id, current) and current != role
        and "customer" in {current, role}
        and user_id not in settings.developer_ids()
    ):
        return "Переключение между заказчиком и рабочей ролью недоступно."
    store.set_role(user_id, role)
    return None
