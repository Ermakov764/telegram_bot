"""Signed HTTP transport to the CRM durable ingress."""
from __future__ import annotations

import asyncio
import json
import secrets
import aiohttp
from .signing import HEADER_REQUEST_ID, signed_headers

class CRMError(Exception):
    def __init__(self, status: int, code: str, message: str, request_id: str | None):
        super().__init__(f"{status} {code}: {message}")
        self.status = status
        self.code = code
        self.message = message
        self.request_id = request_id


class IngressClient:
    def __init__(self, base_url: str, *, kid: str, secret: str, timeout_seconds: float = 10.0,
                 connect_timeout_seconds: float = 3.0, get_retries: int = 2):
        self._base_url = base_url.rstrip("/")
        self._kid = kid
        self._secret = secret.encode("utf-8")
        self._timeout = aiohttp.ClientTimeout(total=timeout_seconds, connect=connect_timeout_seconds)
        self._get_retries = get_retries
        self._http: aiohttp.ClientSession | None = None

    async def __aenter__(self) -> "IngressClient":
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
            raise RuntimeError("IngressClient must be used as an async context manager")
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
                        error = payload.get("error") or {}
                        if not isinstance(error, dict):
                            error = {}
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

    async def ingest_update(self, telegram_id: int, bot_id: int, update: dict) -> dict:
        from .protocol import INGRESS_PATH

        return await self._send("POST", INGRESS_PATH, acting_user_id=telegram_id,
                                body={"bot_id": bot_id, "update": update})

