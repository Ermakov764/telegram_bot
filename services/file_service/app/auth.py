from fastapi import Depends, Header, HTTPException

from app.config import settings


def require_internal_auth(x_file_service_token: str | None = Header(default=None)) -> None:
    if not x_file_service_token or x_file_service_token != settings.internal_auth_key:
        raise HTTPException(401, detail={"code": "ACCESS_REVOKED", "message": "Unauthorized"})