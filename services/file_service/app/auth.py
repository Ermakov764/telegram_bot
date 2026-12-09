from fastapi import Depends, Header, HTTPException

from app.config import settings
from app.errors import UfsError


def require_internal_auth(x_file_service_token: str | None = Header(default=None)) -> None:
    if not x_file_service_token or x_file_service_token != settings.internal_auth_key:
        raise HTTPException(401, detail={"code": "ACCESS_REVOKED", "message": "Unauthorized"})


def require_scope_id(x_scope_id: str | None = Header(default=None, alias="X-Scope-Id")) -> str:
    if not x_scope_id or not x_scope_id.strip():
        raise UfsError("ACCESS_REVOKED", "Заголовок X-Scope-Id обязателен", status=403)
    return x_scope_id.strip()