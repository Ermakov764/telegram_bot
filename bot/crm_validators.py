"""Shared input validators for CRM mutations (audit CRM-01)."""
from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException


def require(condition, text, status=422):
    if not condition:
        raise HTTPException(status, text)


def money_integer(value, label, *, minimum=0, maximum=49_999_999):
    try:
        number = int(value)
    except (ValueError, TypeError):
        raise HTTPException(422, f"Укажите {label}")
    require(
        str(number) == str(value).strip() and minimum <= number <= maximum,
        f"Некорректное значение: {label}",
    )
    return number


def telegram_id(value, label="ID"):
    if isinstance(value, bool) or value is None:
        raise HTTPException(422, f"Некорректный {label}")
    text = str(value).strip()
    if not text.isascii() or not text.isdecimal() or len(text) > 19:
        raise HTTPException(422, f"Некорректный {label}")
    uid = int(text)
    if not 0 < uid <= 2**63 - 1:
        raise HTTPException(422, f"Некорректный {label}")
    return uid


def date_value(value, label):
    try:
        parsed = datetime.fromisoformat(value)
    except (ValueError, TypeError):
        raise HTTPException(422, f"Укажите {label}")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZoneInfo("Europe/Moscow"))
    return parsed.astimezone(timezone.utc).isoformat()


def text_value(payload, key, label, *, limit=4000):
    value = payload.get(key)
    require(isinstance(value, str) and bool(value.strip()) and len(value.strip()) <= limit, f"Укажите {label}")
    return value.strip()
