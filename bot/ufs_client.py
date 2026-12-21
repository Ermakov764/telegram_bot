"""Low-level HTTP transport for Universal File Service.

The client owns URL construction, authentication headers, timeouts and error
mapping. Public helpers in ``bot.file_service_client`` delegate to this class so
their historical import paths and patch points stay valid.
"""
from __future__ import annotations

from typing import Any

import httpx


class FileServiceError(RuntimeError):
    def __init__(self, code: str, message: str, *, status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


class UfsClient:
    def __init__(
        self,
        base_url: str,
        auth_key: str,
        *,
        transport: httpx.BaseTransport | None = None,
    ):
        self.base_url = (base_url or "").rstrip("/")
        self.auth_key = auth_key
        self.transport = transport

    def headers(
        self,
        *,
        scope_id: str = "",
        idempotency_key: str = "",
    ) -> dict[str, str]:
        headers = {"X-File-Service-Token": self.auth_key}
        if scope_id:
            headers["X-Scope-Id"] = scope_id
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return headers

    def _url(self, path: str) -> str:
        return f"{self.base_url}{path}"

    def _client(self, timeout: float) -> httpx.Client:
        kwargs: dict[str, Any] = {"timeout": timeout}
        if self.transport is not None:
            kwargs["transport"] = self.transport
        return httpx.Client(**kwargs)

    @staticmethod
    def _raise_for(response: httpx.Response, code: str) -> None:
        if response.status_code >= 400:
            raise FileServiceError(
                code,
                response.text,
                status=response.status_code,
            )

    def request(
        self,
        method: str,
        path: str,
        *,
        scope_id: str = "",
        params: dict | None = None,
        json_body: dict | list | None = None,
        content: bytes | str | None = None,
        timeout: float = 60.0,
    ) -> httpx.Response:
        with self._client(timeout) as client:
            return client.request(
                method,
                self._url(path),
                params=params,
                json=json_body,
                content=content,
                headers=self.headers(scope_id=scope_id),
            )

    def request_json(
        self,
        method: str,
        path: str,
        *,
        scope_id: str = "",
        params: dict | None = None,
        json_body: dict | list | None = None,
        timeout: float = 60.0,
        error_code: str = "UFS_ERROR",
    ) -> dict:
        response = self.request(
            method,
            path,
            scope_id=scope_id,
            params=params,
            json_body=json_body,
            timeout=timeout,
        )
        self._raise_for(response, error_code)
        if response.status_code == 204:
            return {}
        return response.json()

    def request_bytes(
        self,
        path: str,
        *,
        scope_id: str = "",
        timeout: float = 120.0,
        error_code: str = "FILE_NOT_FOUND",
    ) -> tuple[bytes, str]:
        response = self.request("GET", path, scope_id=scope_id, timeout=timeout)
        self._raise_for(response, error_code)
        mime = (
            response.headers.get("content-type") or "application/octet-stream"
        )
        return response.content, mime


    def upload(
        self,
        *,
        scope_id: str,
        actor_id: str,
        name: str,
        raw: bytes,
        idempotency_key: str,
        source: str = "crm",
        target_file_id: str | None = None,
    ) -> str:
        body = {
            "scope_id": scope_id,
            "actor_id": str(actor_id),
            "name": name,
            "size_bytes": len(raw),
            "source": source,
        }
        if target_file_id:
            body["target_file_id"] = target_file_id
        with self._client(120.0) as client:
            create = client.post(
                self._url("/internal/v1/uploads"),
                json=body,
                headers=self.headers(
                    scope_id=scope_id,
                    idempotency_key=idempotency_key,
                ),
            )
            self._raise_for(create, "UPLOAD_FAILED")
            payload = create.json()
            if payload.get("version_id"):
                return payload["version_id"]
            upload_id = payload["upload_id"]
            chunk = int(payload.get("chunk_size") or len(raw))
            method = payload.get("method") or "single-part"
            if method == "multipart" and chunk > 0:
                part_no = 0
                offset = 0
                while offset < len(raw):
                    piece = raw[offset : offset + chunk]
                    put = client.put(
                        self._url(
                            f"/internal/v1/uploads/{upload_id}"
                            f"/parts/{part_no}"
                        ),
                        content=piece,
                        headers=self.headers(scope_id=scope_id),
                    )
                    self._raise_for(put, "UPLOAD_FAILED")
                    offset += len(piece)
                    part_no += 1
            else:
                put = client.put(
                    self._url(f"/internal/v1/uploads/{upload_id}/parts/0"),
                    content=raw,
                    headers=self.headers(scope_id=scope_id),
                )
                self._raise_for(put, "UPLOAD_FAILED")
            done = client.post(
                self._url(f"/internal/v1/uploads/{upload_id}/complete"),
                headers=self.headers(scope_id=scope_id),
            )
            self._raise_for(done, "UPLOAD_FAILED")
            return done.json()["version_id"]

