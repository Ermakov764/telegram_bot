"""Reusable HTTP responses for file downloads.

Mini App endpoints serve the same bytes from Telegram and UFS. Keep range
parsing, cache headers and browser fallback markup in one adapter instead of
repeating them across FastAPI modules.
"""
from __future__ import annotations

from pathlib import Path

import json

from fastapi import HTTPException, Request, Response

from bot.http_range import RangeHeaderError, parse_byte_range
from bot.webapp_files import content_disposition_filename


def file_range_response(
    raw: bytes,
    mime: str,
    name: str,
    request: Request,
    *,
    inline: bool = False,
    cache_control: str = "no-store",
) -> Response:
    """Return a full or single-range response with safe download headers."""
    size = len(raw)
    headers = {
        "Content-Disposition": content_disposition_filename(name, inline=inline),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": cache_control,
        "Accept-Ranges": "bytes",
    }
    range_header = (request.headers.get("range") or "").strip()
    if not range_header:
        return Response(raw, media_type=mime, headers=headers)
    try:
        byte_range = parse_byte_range(range_header, size)
    except RangeHeaderError as exc:
        raise HTTPException(
            416,
            "Некорректный Range",
            headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes"},
        ) from exc
    if byte_range is None:
        raise HTTPException(
            416,
            "Range not satisfiable",
            headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes"},
        )
    headers["Content-Range"] = f"bytes {byte_range.start}-{byte_range.end}/{size}"
    headers["Content-Length"] = str(byte_range.length)
    return Response(
        raw[byte_range.start : byte_range.end + 1],
        status_code=206,
        media_type=mime,
        headers=headers,
    )


def browser_download_page(content_path: str, default_name: str) -> str:
    """Fallback page that downloads a file with fetch and closes the tab."""
    url_js = json.dumps(content_path, ensure_ascii=False)
    name_js = json.dumps(default_name, ensure_ascii=False)
    template = (Path(__file__).parent / "templates" / "browser_download.html").read_text(encoding="utf-8")
    return template.format(name_js=name_js, url_js=url_js)
