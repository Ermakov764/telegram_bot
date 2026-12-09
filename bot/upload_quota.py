"""In-memory upload quotas until object storage migration (audit CRM-10, transitional)."""
from __future__ import annotations

import time
from fastapi import HTTPException

APP_QUOTA_BYTES = 500 * 1024 * 1024
RATE_WINDOW_SEC = 60
RATE_MAX_BYTES_PER_WINDOW = 80 * 1024 * 1024


def _usage(meta: dict) -> dict:
    return meta.setdefault("upload_usage", {"bytes": 0, "window_start": 0.0, "window_bytes": 0})


def reserve_upload_bytes(meta: dict, nbytes: int, *, label: str = "заявки") -> None:
    if nbytes <= 0:
        raise HTTPException(413, "Пустой файл")
    usage = _usage(meta)
    total = int(usage.get("bytes") or 0) + nbytes
    if total > APP_QUOTA_BYTES:
        raise HTTPException(413, f"Превышена квота загрузок для {label}")
    now = time.time()
    window_start = float(usage.get("window_start") or 0)
    window_bytes = int(usage.get("window_bytes") or 0)
    if now - window_start > RATE_WINDOW_SEC:
        window_start, window_bytes = now, 0
    window_bytes += nbytes
    if window_bytes > RATE_MAX_BYTES_PER_WINDOW:
        raise HTTPException(429, "Слишком много загрузок. Подождите минуту и повторите")
    usage["bytes"] = total
    usage["window_start"] = window_start
    usage["window_bytes"] = window_bytes


def release_upload_bytes(meta: dict, nbytes: int) -> None:
    usage = _usage(meta)
    usage["bytes"] = max(0, int(usage.get("bytes") or 0) - max(0, nbytes))