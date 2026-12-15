"""Internal API for the Telegram Service.

Every route is signed, scoped to one operation and checked against live CRM state. Routes
here return only what the acting user may see; the Telegram Service does not decide access.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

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
