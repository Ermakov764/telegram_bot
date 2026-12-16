"""Typed client of the CRM internal API, used by the Telegram Service.

Each attempt is signed with a fresh timestamp and nonce. Only idempotent GET requests are
retried, and only on connection failures or timeouts. Sessions are issued and refreshed
automatically; a session rejected by the CRM is replaced once without asking the user to
press /start again.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


from services.telegram_service.client import IngressClient, CRMError  # noqa: F401

SESSION_RENEW_BEFORE = timedelta(seconds=120)
RECOVERABLE_SESSION_CODES = frozenset({"session_invalid", "session_expired", "session_revoked", "session_required"})


def idempotency_key(operation: str, *parts: object) -> str:
    """Stable business-operation key: the operation name plus object/step identifiers.

    The transport nonce of each HTTP attempt changes, but this key stays the same for
    the same logical operation, so a retry after a lost response is replayed, not repeated.
    """
    return ":".join([operation, *[str(part) for part in parts]])


@dataclass
class _Session:
    token: str
    expires_at: datetime


class CRMClient(IngressClient):
    """Actor-scoped CRM commands retained for internal API consumers."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._sessions: dict[int, _Session] = {}

    async def _session_token(self, telegram_id: int, *, force: bool = False) -> str:
        current = self._sessions.get(telegram_id)
        if not force and current and current.expires_at - datetime.now(timezone.utc) > SESSION_RENEW_BEFORE:
            return current.token
        data = await self._send("POST", "/internal/v1/sessions", acting_user_id=telegram_id, body={})
        session = _Session(token=data["session_token"], expires_at=datetime.fromisoformat(data["expires_at"]))
        self._sessions[telegram_id] = session
        return session.token

    async def _call(self, method: str, path: str, telegram_id: int, body: dict | None = None,
                    idempotency_key: str | None = None) -> dict:
        token = await self._session_token(telegram_id)
        try:
            return await self._send(method, path, acting_user_id=telegram_id, body=body,
                                    session_token=token, idempotency_key=idempotency_key)
        except CRMError as error:
            if error.code not in RECOVERABLE_SESSION_CODES:
                raise
            self._sessions.pop(telegram_id, None)
            token = await self._session_token(telegram_id, force=True)
            return await self._send(method, path, acting_user_id=telegram_id, body=body,
                                    session_token=token, idempotency_key=idempotency_key)

    async def identity(self, telegram_id: int) -> dict:
        return await self._call("GET", "/internal/v1/identity/me", telegram_id)

    async def application(self, telegram_id: int, application_id: str) -> dict:
        return await self._call("GET", f"/internal/v1/applications/{application_id}", telegram_id)

    async def select_role(self, telegram_id: int, role: str, idempotency_key: str | None = None) -> dict:
        """Choose a role before a session exists; the CRM decides whether it is allowed."""
        return await self._send("POST", "/internal/v1/role", acting_user_id=telegram_id,
                                body={"role": role}, idempotency_key=idempotency_key)

    async def create_draft(self, telegram_id: int, idempotency_key: str | None = None) -> dict:
        return await self._call("POST", "/internal/v1/applications/drafts", telegram_id,
                                body={}, idempotency_key=idempotency_key)

    async def read_draft(self, telegram_id: int, application_id: str) -> dict:
        return await self._call("GET", f"/internal/v1/applications/{application_id}/draft", telegram_id)

    async def update_draft(self, telegram_id: int, application_id: str, *, version: int,
                           idempotency_key: str | None = None, **fields) -> dict:
        return await self._call(
            "PATCH", f"/internal/v1/applications/{application_id}/draft", telegram_id,
            body={"version": version, **fields}, idempotency_key=idempotency_key,
        )

    async def submit_application(self, telegram_id: int, application_id: str,
                                 idempotency_key: str | None = None) -> dict:
        return await self._call(
            "POST", f"/internal/v1/applications/{application_id}/submit", telegram_id,
            body={}, idempotency_key=idempotency_key,
        )

    async def list_drafts(self, telegram_id: int) -> list[dict]:
        data = await self._call("GET", "/internal/v1/applications/drafts", telegram_id)
        return data.get("drafts") or []

    async def list_applications(self, telegram_id: int) -> list[dict]:
        data = await self._call("GET", "/internal/v1/applications", telegram_id)
        return data.get("applications") or []

    async def list_orders(self, telegram_id: int) -> list[dict]:
        data = await self._call("GET", "/internal/v1/orders", telegram_id)
        return data.get("orders") or []

    async def delete_draft(self, telegram_id: int, application_id: str,
                           idempotency_key: str | None = None) -> dict:
        return await self._call(
            "DELETE", f"/internal/v1/applications/{application_id}/draft", telegram_id,
            idempotency_key=idempotency_key,
        )


_client: CRMClient | None = None


def set_client(client: CRMClient | None) -> None:
    global _client
    _client = client


def get_client() -> CRMClient:
    if _client is None:
        raise RuntimeError("CRMClient is not configured; set CRM_API_BASE_URL and CRM_SERVICE_KEYS_JSON")
    return _client


def build_crm_client(*, required_scope: str | None = None) -> CRMClient:
    """Build one CRMClient for the process lifetime from the telegram-service key."""
    from bot.config import settings

    base_url = (settings.crm_api_base_url or "").strip()
    if not base_url:
        raise RuntimeError("CRM_API_BASE_URL is not configured")
    keys = json.loads(settings.crm_service_keys_json or "[]")
    telegram = next((item for item in keys if item.get("service") == "telegram-service"
                     and (required_scope is None or required_scope in item.get("scopes", []))), None)
    if telegram is None:
        raise RuntimeError("A telegram-service key with the required scope is missing from CRM_SERVICE_KEYS_JSON")
    return CRMClient(base_url, kid=telegram["kid"], secret=telegram["secret"])

