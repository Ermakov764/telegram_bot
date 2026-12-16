"""Typed client of the CRM internal API, used by the Telegram Service.

Each attempt is signed with a fresh timestamp and nonce. Only idempotent GET requests are
retried, and only on connection failures or timeouts. Sessions are issued and refreshed
automatically; a session rejected by the CRM is replaced once without asking the user to
press /start again.
"""
from __future__ import annotations

import asyncio
import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import aiohttp

from bot.service_signing import HEADER_REQUEST_ID, signed_headers

SESSION_RENEW_BEFORE = timedelta(seconds=120)
RECOVERABLE_SESSION_CODES = frozenset({"session_invalid", "session_expired", "session_revoked", "session_required"})


def idempotency_key(operation: str, *parts: object) -> str:
    """Stable business-operation key: the operation name plus object/step identifiers.

    The transport nonce of each HTTP attempt changes, but this key stays the same for
    the same logical operation, so a retry after a lost response is replayed, not repeated.
    """
    return ":".join([operation, *[str(part) for part in parts]])


class CRMError(Exception):
    def __init__(self, status: int, code: str, message: str, request_id: str | None):
        super().__init__(f"{status} {code}: {message}")
        self.status = status
        self.code = code
        self.message = message
        self.request_id = request_id


@dataclass
class _Session:
    token: str
    expires_at: datetime


class CRMClient:
    def __init__(self, base_url: str, *, kid: str, secret: str, timeout_seconds: float = 10.0,
                 connect_timeout_seconds: float = 3.0, get_retries: int = 2):
        self._base_url = base_url.rstrip("/")
        self._kid = kid
        self._secret = secret.encode("utf-8")
        self._timeout = aiohttp.ClientTimeout(total=timeout_seconds, connect=connect_timeout_seconds)
        self._get_retries = get_retries
        self._sessions: dict[int, _Session] = {}
        self._http: aiohttp.ClientSession | None = None

    async def __aenter__(self) -> "CRMClient":
        self._http = aiohttp.ClientSession(timeout=self._timeout)
        return self

    async def __aexit__(self, *exc_info) -> None:
        await self.close()

    async def close(self) -> None:
        if self._http is not None:
            await self._http.close()
            self._http = None

    async def _send(self, method: str, path: str, *, acting_user_id: int, body: dict | None = None,
                    session_token: str | None = None, idempotency_key: str | None = None) -> dict:
        if self._http is None:
            raise RuntimeError("CRMClient must be used as an async context manager")
        raw = b"" if body is None else json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        attempts = 1 + (self._get_retries if method == "GET" else 0)
        last_error: Exception | None = None
        for attempt in range(attempts):
            request_id = secrets.token_hex(8)
            headers = signed_headers(
                method=method, path=path, body=raw, acting_user_id=acting_user_id, kid=self._kid,
                secret=self._secret, request_id=request_id, session_token=session_token,
            )
            if idempotency_key:
                headers["Idempotency-Key"] = idempotency_key
            if body is not None:
                headers["Content-Type"] = "application/json"
            try:
                async with self._http.request(method, self._base_url + path, data=raw or None,
                                              headers=headers) as response:
                    try:
                        payload = await response.json(content_type=None)
                    except (aiohttp.ContentTypeError, ValueError):
                        raise CRMError(response.status, "bad_response", "CRM вернул не JSON",
                                       response.headers.get(HEADER_REQUEST_ID))
                    if not isinstance(payload, dict):
                        raise CRMError(response.status, "bad_response", "Неожиданный формат ответа",
                                       response.headers.get(HEADER_REQUEST_ID))
                    if response.status >= 400:
                        error = (payload or {}).get("error") or {}
                        raise CRMError(
                            response.status,
                            error.get("code") or f"HTTP_{response.status}",
                            error.get("message") or "",
                            response.headers.get(HEADER_REQUEST_ID) or error.get("request_id"),
                        )
                    return payload.get("data")
            except (aiohttp.ClientConnectionError, asyncio.TimeoutError) as exc:
                last_error = exc
                if attempt + 1 >= attempts:
                    break
                await asyncio.sleep(0.2 * (attempt + 1))
        raise CRMError(503, "crm_unavailable", str(last_error), None)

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

    async def ingest_update(self, telegram_id: int, bot_id: int, update: dict) -> dict:
        from bot.telegram_protocol import INGRESS_PATH

        return await self._send("POST", INGRESS_PATH, acting_user_id=telegram_id,
                                body={"bot_id": bot_id, "update": update})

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

