from __future__ import annotations

import mimetypes


BLOCKED_MIME = {
    "application/x-msdownload",
    "application/x-dosexec",
    "application/javascript",
    "text/html",
    "image/svg+xml",
}


def detect_mime(filename: str, raw: bytes) -> str:
    guess, _ = mimetypes.guess_type(filename)
    mime = (guess or "application/octet-stream").lower()
    if raw[:2] == b"MZ":
        return "application/x-dosexec"
    if raw.startswith(b"%PDF"):
        return "application/pdf"
    if raw.startswith(b"PK\x03\x04"):
        if filename.lower().endswith(".xlsx"):
            return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        if filename.lower().endswith(".docx"):
            return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        return "application/zip"
    return mime


def is_blocked_mime(mime: str, *, name: str = "") -> bool:
    lower = (name or "").lower()
    if lower.endswith(".svg") or mime == "image/svg+xml":
        return True
    if lower.endswith((".html", ".htm")):
        return True
    m = mime.lower()
    return any(m == blocked or m.startswith("application/x-ms") for blocked in BLOCKED_MIME)