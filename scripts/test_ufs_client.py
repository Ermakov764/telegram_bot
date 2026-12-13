"""Unit checks for the UFS HTTP transport and its facade delegation."""
import sys
from pathlib import Path
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot import file_service_client as facade
from bot.ufs_client import FileServiceError, UfsClient

calls = []


def handler(request: httpx.Request) -> httpx.Response:
    calls.append(request)
    if request.method == "GET" and request.url.path.endswith("/original"):
        assert request.headers["X-File-Service-Token"] == "secret"
        assert request.headers["X-Scope-Id"] == "scope-1"
        return httpx.Response(
            200,
            content=b"raw-bytes",
            headers={"content-type": "application/pdf"},
        )
    if request.method == "GET" and request.url.path.endswith("/derivatives"):
        return httpx.Response(
            200,
            json={"items": [{"id": "d1", "kind": "thumbnail", "state": "ready"}]},
        )
    if request.method == "GET" and request.url.path.endswith("/d1/content"):
        return httpx.Response(
            200,
            content=b"thumb",
            headers={"content-type": "image/png"},
        )
    if request.method == "GET" and request.url.path.endswith("/empty"):
        return httpx.Response(204)
    if request.method == "GET" and request.url.path.endswith("/missing"):
        return httpx.Response(404, text="missing")
    if request.method == "POST" and request.url.path.endswith("/uploads"):
        return httpx.Response(
            200,
            json={"upload_id": "u1", "chunk_size": 3, "method": "multipart"},
        )
    if request.method == "PUT" and "/parts/" in request.url.path:
        return httpx.Response(204)
    if request.method == "POST" and request.url.path.endswith("/complete"):
        return httpx.Response(200, json={"version_id": "v1"})
    raise AssertionError(f"unexpected request: {request.method} {request.url}")


transport = httpx.MockTransport(handler)
ufs = UfsClient("https://ufs.test/", "secret", transport=transport)

assert ufs.base_url == "https://ufs.test"
assert ufs.headers(scope_id="s", idempotency_key="k") == {
    "X-File-Service-Token": "secret",
    "X-Scope-Id": "s",
    "Idempotency-Key": "k",
}

payload = ufs.request_json(
    "GET",
    "/internal/v1/versions/v1/derivatives",
    scope_id="scope-1",
)
assert payload["items"][0]["id"] == "d1"
assert ufs.request_json("GET", "/internal/v1/empty") == {}

assert ufs.request_bytes(
    "/internal/v1/versions/v1/original",
    scope_id="scope-1",
) == (b"raw-bytes", "application/pdf")

try:
    ufs.request_json("GET", "/internal/v1/missing")
except FileServiceError as error:
    assert error.code == "UFS_ERROR"
    assert error.status == 404
    assert str(error) == "missing"
else:
    raise AssertionError("HTTP error was not mapped")

with patch.object(facade, "_client", return_value=ufs):
    assert facade.fetch_original("v1", "scope-1") == (
        b"raw-bytes",
        "application/pdf",
    )
    assert facade.fetch_derivatives("v1", "scope-1")["items"][0]["id"] == "d1"
    assert facade.fetch_derivative_bytes("v1", "scope-1", "thumbnail") == (
        b"thumb",
        "image/png",
    )

assert [request.method for request in calls[:2]] == ["GET", "GET"]
assert calls[0].headers["X-Scope-Id"] == "scope-1"

parts = []
calls.clear()


def upload_handler(request: httpx.Request) -> httpx.Response:
    calls.append(request)
    if request.method == "POST" and request.url.path.endswith("/uploads"):
        assert request.headers["Idempotency-Key"] == "idem"
        return httpx.Response(
            200,
            json={"upload_id": "u1", "chunk_size": 3, "method": "multipart"},
        )
    if request.method == "PUT" and "/parts/" in request.url.path:
        parts.append(request.content)
        return httpx.Response(204)
    if request.method == "POST" and request.url.path.endswith("/complete"):
        return httpx.Response(200, json={"version_id": "v1"})
    raise AssertionError(f"unexpected request: {request.method} {request.url}")


upload_client = UfsClient(
    "https://ufs.test",
    "secret",
    transport=httpx.MockTransport(upload_handler),
)
assert upload_client.upload(
    scope_id="scope-1",
    actor_id=7,
    name="file.bin",
    raw=b"abcdefg",
    idempotency_key="idem",
) == "v1"
assert parts == [b"abc", b"def", b"g"]
assert calls[0].headers["X-Scope-Id"] == "scope-1"
assert calls[0].headers["Idempotency-Key"] == "idem"

print("PASS UFS client transport, upload multipart and facade delegation")
