"""Upload safety checks without external AV (audit CRM-13, transitional)."""
from __future__ import annotations

from fastapi import HTTPException

BLOCKED_EXTENSIONS = {
    ".exe",
    ".bat",
    ".cmd",
    ".com",
    ".msi",
    ".scr",
    ".ps1",
    ".vbs",
    ".js",
    ".jar",
    ".apk",
    ".dmg",
    ".hta",
    ".dll",
    ".sys",
    ".reg",
    ".iso",
}
BLOCKED_MIME_PREFIXES = ("application/x-msdownload", "application/x-dosexec", "application/java-archive")


def assert_upload_allowed(filename: str, mime: str = "", *, raw: bytes | None = None) -> None:
    name = (filename or "file").lower()
    for ext in BLOCKED_EXTENSIONS:
        if name.endswith(ext):
            raise HTTPException(415, "Этот тип файла запрещён к загрузке")
    mime_l = (mime or "").lower()
    if any(mime_l.startswith(prefix) for prefix in BLOCKED_MIME_PREFIXES):
        raise HTTPException(415, "Этот тип файла запрещён к загрузке")
    if raw is not None and raw[:2] == b"MZ":
        raise HTTPException(415, "Исполняемые файлы запрещены")