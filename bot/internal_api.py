"""Internal API for the Telegram Service.

Every route is signed, scoped to one operation and checked against live CRM state. Routes
here return only what the acting user may see; the Telegram Service does not decide access.
"""
from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from bot.config import settings
from bot.service_auth import ServiceCall, audit_route_denial, authenticate, issue_session, revoke_session
from bot.storage import store

router = APIRouter(prefix="/internal/v1")


def service_operation(operation: str, *, needs_session: bool = True):
    async def dependency(request: Request) -> ServiceCall:
        return await authenticate(request, operation, needs_session=needs_session)

    return dependency


def _envelope(data) -> dict:
    return {"success": True, "data": data, "error": None}


@router.get("/identity/me")
async def identity_me(call: ServiceCall = Depends(service_operation("identity.read"))) -> dict:
    return _envelope({"telegram_id": call.acting_user_id, "role": call.role})


@router.post("/sessions", status_code=201)
async def create_session(
    call: ServiceCall = Depends(service_operation("session.issue", needs_session=False)),
) -> dict:
    token, expires = issue_session(kid=call.kid, telegram_id=call.acting_user_id)
    return _envelope({"session_token": token, "expires_at": expires.isoformat()})


@router.post("/sessions/revoke")
async def revoke_current_session(
    request: Request, call: ServiceCall = Depends(service_operation("session.issue")),
) -> dict:
    revoked = revoke_session(request.headers["X-Session-Token"])
    return _envelope({"revoked": revoked})


def _may_read_application(app, call: ServiceCall) -> bool:
    if app.customer_telegram_id == call.acting_user_id:
        return True
    if call.role == "manager":
        allowed, _tip = store.manager_may_act_on_application(app.id, call.acting_user_id)
        return bool(allowed)
    return False


@router.get("/applications/drafts")
async def list_drafts(call: ServiceCall = Depends(service_operation("application.draft.read"))) -> dict:
    if call.role != "customer":
        audit_route_denial(call, reason="role_denied", status_code=403)
        raise HTTPException(403, detail={"code": "role_denied", "message": "Только заказчик просматривает черновики"})
    rows = [
        {"id": app.id, "status": app.status, "created_at": app.created_at}
        for app in store.applications.values()
        if app.customer_telegram_id == call.acting_user_id and app.status == "draft"
    ]
    return _envelope({"drafts": rows})


@router.get("/applications/{application_id}")
async def read_application(
    application_id: str, call: ServiceCall = Depends(service_operation("application.read")),
) -> dict:
    app = store.applications.get(application_id)
    if app is None:
        audit_route_denial(call, reason="not_found", status_code=404)
        raise HTTPException(404, detail={"code": "not_found", "message": "Заявка не найдена"})
    if not _may_read_application(app, call):
        audit_route_denial(call, reason="object_access_denied", status_code=403)
        raise HTTPException(403, detail={"code": "object_access_denied", "message": "Заявка недоступна"})
    return _envelope({
        "id": app.id,
        "status": app.status,
        "work_type_name": app.work_type_name,
        "topic": app.topic,
    })
def role_allowed(user_id: int, role: str) -> bool:
    """CRM decides whether a Telegram user may select the requested role."""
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


class RoleSelectIn(BaseModel):
    role: str


class DraftUpdateIn(BaseModel):
    version: int
    work_type_code: str | None = None
    work_type_name: str | None = None
    topic: str | None = None
    description: str | None = None
    discipline: str | None = None
    customer_deadline_at: str | None = None
    parts_count: int | None = None
    detailed_form: bool | None = None
    work_details: dict | None = None
    draft_attachments: list | None = None


_DRAFT_FIELDS = frozenset({
    "work_type_code", "work_type_name", "topic", "description", "discipline",
    "customer_deadline_at", "parts_count", "detailed_form", "work_details",
    "draft_attachments",
})


def _draft_payload(app) -> dict:
    return {
        "id": app.id,
        "status": app.status,
        "version": app.draft_version,
        "customer_number": app.customer_number,
        "work_type_code": app.work_type_code,
        "work_type_name": app.work_type_name,
        "topic": app.topic,
        "description": app.description,
        "discipline": app.discipline,
        "customer_deadline_at": app.customer_deadline_at,
        "parts_count": app.parts_count,
        "detailed_form": app.detailed_form,
        "work_details": app.work_details,
        "draft_attachments": app.draft_attachments,
    }


def _draft_for_call(application_id: str, call: ServiceCall):
    app = store.applications.get(application_id)
    if app is None:
        audit_route_denial(call, reason="not_found", status_code=404)
        raise HTTPException(404, detail={"code": "not_found", "message": "Черновик не найден"})
    if not _may_read_application(app, call):
        audit_route_denial(call, reason="object_access_denied", status_code=403)
        raise HTTPException(403, detail={"code": "object_access_denied", "message": "Черновик недоступен"})
    return app


@router.post("/role")
async def select_role(
    body: RoleSelectIn,
    call: ServiceCall = Depends(service_operation("role.select", needs_session=False)),
) -> dict:
    role = (body.role or "").strip()
    if not role_allowed(call.acting_user_id, role):
        audit_route_denial(call, reason="role_not_allowed", status_code=403)
        raise HTTPException(403, detail={"code": "role_not_allowed", "message": "Роль недоступна для этого аккаунта"})
    store.set_role(call.acting_user_id, role)
    return _envelope({"telegram_id": call.acting_user_id, "role": role})


@router.post("/applications/drafts", status_code=201)
async def create_draft(
    call: ServiceCall = Depends(service_operation("application.draft.create")),
) -> dict:
    if call.role != "customer":
        audit_route_denial(call, reason="role_denied", status_code=403)
        raise HTTPException(403, detail={"code": "role_denied", "message": "Только заказчик создаёт заявки"})
    app = store.create_application(call.acting_user_id)
    app.detailed_form = True
    store.save()
    return _envelope({"id": app.id, "status": app.status, "version": app.draft_version})


@router.get("/applications/{application_id}/draft")
async def read_draft(
    application_id: str, call: ServiceCall = Depends(service_operation("application.draft.read")),
) -> dict:
    app = _draft_for_call(application_id, call)
    return _envelope(_draft_payload(app))


@router.patch("/applications/{application_id}/draft")
async def update_draft(
    application_id: str,
    body: DraftUpdateIn,
    call: ServiceCall = Depends(service_operation("application.draft.update")),
) -> dict:
    app = _draft_for_call(application_id, call)
    if app.status != "draft":
        raise HTTPException(409, detail={"code": "already_submitted", "message": "Черновик уже отправлен"})
    if body.version != app.draft_version:
        raise HTTPException(
            409, detail={"code": "stale_version", "message": "Черновик изменился, обновите данные"},
        )
    updates = body.model_dump(exclude_unset=True)
    updates.pop("version", None)
    new_code = updates.get("work_type_code")
    if new_code is not None and new_code != app.work_type_code:
        app.parts_count = 0
        app.work_details = {}
    for key in _DRAFT_FIELDS:
        if key in updates:
            setattr(app, key, updates[key])
    app.draft_version += 1
    store.save()
    return _envelope(_draft_payload(app))


@router.post("/applications/{application_id}/submit")
async def submit_application(
    application_id: str, call: ServiceCall = Depends(service_operation("application.submit")),
) -> dict:
    app = _draft_for_call(application_id, call)
    if app.status != "draft":
        # Idempotent replay after a lost HTTP response: the draft is already submitted.
        return _envelope({"id": app.id, "status": app.status})
    submitted = store.submit_application(app.id)
    if not submitted:
        raise HTTPException(422, detail={"code": "incomplete", "message": "Заполните обязательные поля заявки"})
    return _envelope({"id": submitted.id, "status": submitted.status})



@router.delete("/applications/{application_id}/draft")
async def delete_draft(
    application_id: str, call: ServiceCall = Depends(service_operation("application.draft.delete")),
) -> dict:
    app = _draft_for_call(application_id, call)
    if app.status != "draft":
        return _envelope({"id": app.id, "deleted": False})
    del store.applications[app.id]
    store.save()
    return _envelope({"id": app.id, "deleted": True})


@router.get("/applications")
async def list_applications(call: ServiceCall = Depends(service_operation("application.read"))) -> dict:
    rows = [
        asdict(app) for app in store.applications.values()
        if app.customer_telegram_id == call.acting_user_id
    ]
    return _envelope({"applications": rows})


@router.get("/orders")
async def list_orders(call: ServiceCall = Depends(service_operation("order.read"))) -> dict:
    rows = [
        asdict(order) for order in store.orders.values()
        if order.customer_telegram_id == call.acting_user_id
    ]
    return _envelope({"orders": rows})

