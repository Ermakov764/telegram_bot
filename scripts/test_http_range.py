#!/usr/bin/env python3
"""Regression checks for HTTP Range handling in UFS and manager proxy."""

from __future__ import annotations

import sys
import uuid
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
FS = ROOT / "services" / "file_service"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(FS))

from starlette.requests import Request  # noqa: E402

from app.api import routes as ufs_routes  # noqa: E402
from app.errors import UfsError  # noqa: E402
from app.http_range import RangeHeaderError as UfsRangeHeaderError  # noqa: E402
from app.http_range import parse_byte_range as ufs_parse  # noqa: E402
from app.storage import s3 as ufs_s3  # noqa: E402
from bot.http_range import RangeHeaderError as BotRangeHeaderError  # noqa: E402
from bot.http_range import parse_byte_range as bot_parse  # noqa: E402
from bot.file_http import browser_download_page, file_range_response  # noqa: E402


def _request(range_header: str | None = None) -> Request:
    headers = []
    if range_header is not None:
        headers.append((b"range", range_header.encode("latin-1")))
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": headers,
            "query_string": b"",
        }
    )


def _range(parse, raw: str, size: int) -> tuple[int, int] | None:
    parsed = parse(raw, size)
    return None if parsed is None else (parsed.start, parsed.end)


def _header(headers, name: str) -> str:
    return {str(key).lower(): value for key, value in (headers or {}).items()}[name.lower()]


def test_parsers() -> None:
    for parse in (ufs_parse, bot_parse):
        assert _range(parse, "bytes=-500", 2500) == (2000, 2499)
        assert _range(parse, "bytes=-500", 100) == (0, 99)
        assert _range(parse, "bytes=-1", 10) == (9, 9)
        assert _range(parse, "bytes=0-", 10) == (0, 9)
        assert _range(parse, "bytes=2-5", 10) == (2, 5)
        assert _range(parse, "bytes=8-99", 10) == (8, 9)
        assert _range(parse, "bytes=-999", 10) == (0, 9)
        assert _range(parse, "Bytes=0-0", 1) == (0, 0)
        assert _range(parse, "bytes=99-", 10) is None
        assert _range(parse, "bytes=5-3", 10) is None
        assert _range(parse, "bytes=-0", 10) is None
        assert _range(parse, "bytes=0-", 0) is None
        for malformed in (
            "", "items=0-1", "bytes=", "bytes=-", "bytes=1", "bytes=0-1,4-5",
            "bytes=--5", "bytes=+1-2", "bytes=1.5-2",
            f"bytes={'9' * 5000}-", f"bytes=-{'9' * 5000}",
        ):
            try:
                parse(malformed, 10)
            except (UfsRangeHeaderError, BotRangeHeaderError):
                continue
            raise AssertionError(f"malformed range accepted: {malformed!r}")


def test_manager_proxy_suffix() -> None:
    raw = b"0123456789"
    response = file_range_response(raw, "text/plain", "a.txt", _request("bytes=-4"))
    assert response.status_code == 206
    assert response.body == b"6789"
    assert response.headers["content-range"] == "bytes 6-9/10"
    assert response.headers["content-length"] == "4"

    whole_tail = file_range_response(raw, "text/plain", "a.txt", _request("bytes=-50"))
    assert whole_tail.body == raw
    assert whole_tail.headers["content-range"] == "bytes 0-9/10"

    try:
        file_range_response(raw, "text/plain", "a.txt", _request("bytes=99-"))
    except Exception as exc:  # FastAPI HTTPException
        assert getattr(exc, "status_code", None) == 416
        assert _header(exc.headers, "content-range") == "bytes */10"
    else:
        raise AssertionError("unsatisfiable range was accepted")

    page = browser_download_page("/api/file?download=1", "a.txt")
    assert "fetch(url" in page and "a.txt" in page
    assert "ngrok-skip-browser-warning" in page


class _FakeBody:
    def __init__(self, raw: bytes) -> None:
        self.raw = raw
        self.pos = 0
        self.closed = False

    def read(self, size: int) -> bytes:
        piece = self.raw[self.pos : self.pos + size]
        self.pos += len(piece)
        return piece

    def close(self) -> None:
        self.closed = True


class _FakeS3:
    def __init__(self, body: _FakeBody) -> None:
        self.body = body
        self.calls: list[dict] = []

    def get_object(self, **kwargs):
        self.calls.append(kwargs)
        return {"Body": self.body}


def test_s3_range_streams() -> None:
    body = _FakeBody(b"2345678")
    client = _FakeS3(body)
    with patch.object(ufs_s3, "_client", return_value=client):
        chunks = list(ufs_s3.iter_range_chunks("bucket", "key", 2, 8, chunk_size=3))
    assert b"".join(chunks) == b"2345678"
    assert client.calls == [{"Bucket": "bucket", "Key": "key", "Range": "bytes=2-8"}]
    assert max(len(chunk) for chunk in chunks) <= 3
    assert body.closed is True


class _Blob:
    bucket = "bucket"
    storage_key = "key"


class _Version:
    blob = _Blob()
    detected_mime = "text/plain"


def test_ufs_route_suffix() -> None:
    with (
        patch.object(ufs_routes.domain, "assert_version_downloadable", return_value=_Version()),
        patch.object(ufs_routes.s3, "object_size", return_value=10),
        patch.object(ufs_routes.s3, "iter_range_chunks", return_value=iter([b"789"])) as chunks,
    ):
        response = ufs_routes.download_original(
            str(uuid.uuid4()), _request("bytes=-3"), db=None, scope_id="scope"
        )
    assert response.status_code == 206
    assert response.headers["content-range"] == "bytes 7-9/10"
    assert response.headers["content-length"] == "3"
    chunks.assert_called_once_with("bucket", "key", 7, 9)

    with (
        patch.object(ufs_routes.domain, "assert_version_downloadable", return_value=_Version()),
        patch.object(ufs_routes.s3, "object_size", return_value=10),
    ):
        try:
            ufs_routes.download_original(
                str(uuid.uuid4()), _request("bytes=99-"), db=None, scope_id="scope"
            )
        except UfsError as exc:
            assert exc.status_code == 416
            assert _header(exc.headers, "content-range") == "bytes */10"
        else:
            raise AssertionError("unsatisfiable UFS range was accepted")


def main() -> None:
    test_parsers()
    test_manager_proxy_suffix()
    test_s3_range_streams()
    test_ufs_route_suffix()
    print("OK http range")


if __name__ == "__main__":
    main()
