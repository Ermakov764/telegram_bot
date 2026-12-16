"""Draft lifecycle for the customer wizard, dual-mode.

Split mode (``CRM_API_BASE_URL`` set) stores drafts in the CRM through ``CRMClient``.
Legacy single-process mode keeps them in the in-process store. The wizard works with a
local ``ApplicationDraft`` object in both modes; ``save_draft`` persists the current
field values, keeping ``draft_version`` in sync for optimistic concurrency.
"""
from __future__ import annotations

from bot.domain_models import ApplicationDraft
from bot.role_access import split_mode


def _draft_from_payload(payload: dict, user_id: int) -> ApplicationDraft:
    return ApplicationDraft(
        id=payload["id"],
        customer_telegram_id=user_id,
        work_type_code=payload.get("work_type_code") or "",
        work_type_name=payload.get("work_type_name") or "",
        topic=payload.get("topic") or "",
        description=payload.get("description") or "",
        discipline=payload.get("discipline") or "",
        customer_deadline_at=payload.get("customer_deadline_at"),
        work_details=payload.get("work_details") or {},
        detailed_form=bool(payload.get("detailed_form")),
        parts_count=int(payload.get("parts_count") or 0),
        status=payload.get("status") or "draft",
        draft_version=int(payload.get("version") or 0),
        customer_number=payload.get("customer_number") or "",
        draft_attachments=payload.get("draft_attachments") or [],
    )


async def create_draft(user_id: int) -> ApplicationDraft:
    if split_mode():
        from bot.crm_client import get_client

        payload = await get_client().create_draft(user_id)
        return _draft_from_payload(payload, user_id)
    from bot.storage import store

    app = store.create_application(user_id)
    app.detailed_form = True
    store.save()
    return app


async def read_draft(user_id: int, app_id: str) -> ApplicationDraft | None:
    if split_mode():
        from bot.crm_client import CRMError, get_client

        try:
            payload = await get_client().read_draft(user_id, app_id)
        except CRMError:
            return None
        if payload.get("status") != "draft":
            return None
        return _draft_from_payload(payload, user_id)
    from bot.storage import store

    app = store.applications.get(app_id)
    return app if app and app.status == "draft" else None


async def list_drafts(user_id: int) -> list[dict]:
    if split_mode():
        from bot.crm_client import get_client

        return await get_client().list_drafts(user_id)
    from bot.storage import store

    return [
        {"id": app.id, "status": app.status, "created_at": app.created_at}
        for app in store.applications.values()
        if app.customer_telegram_id == user_id and app.status == "draft"
    ]


async def save_draft(app: ApplicationDraft) -> str | None:
    """Persist the current in-memory fields. Returns an error message, or None on success."""
    if split_mode():
        from bot.crm_client import CRMError, get_client

        try:
            payload = await get_client().update_draft(
                app.customer_telegram_id, app.id, version=app.draft_version,
                work_type_code=app.work_type_code, work_type_name=app.work_type_name,
                topic=app.topic, description=app.description, discipline=app.discipline,
                customer_deadline_at=app.customer_deadline_at, parts_count=app.parts_count,
                detailed_form=app.detailed_form, work_details=app.work_details,
                draft_attachments=app.draft_attachments,
            )
        except CRMError as exc:
            return exc.message or "Не удалось сохранить черновик"
        app.draft_version = int(payload.get("version") or app.draft_version)
        return None
    from bot.storage import store

    store.save()
    return None


async def delete_draft(user_id: int, app_id: str) -> None:
    if split_mode():
        from bot.crm_client import get_client

        try:
            await get_client().delete_draft(user_id, app_id)
        except Exception:
            pass
        return
    from bot.storage import store

    if app_id in store.applications:
        del store.applications[app_id]
        store.save()


async def submit_draft(app: ApplicationDraft):
    if split_mode():
        from bot.crm_client import get_client

        payload = await get_client().submit_application(app.customer_telegram_id, app.id)
        app.status = payload.get("status") or app.status
        return app if app.status != "draft" else None
    from bot.storage import store

    return store.submit_application(app.id)
