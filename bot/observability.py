"""Structured logs, request and trace identifiers, and counters for the Prometheus text endpoint.

Logs are JSON lines. Configured secrets (bot token, service keys, passwords from connection
URLs and other internal keys) are masked before a line is written.
"""
from __future__ import annotations

import contextvars
import json
import logging
import re
import threading
import uuid
from datetime import datetime, timezone
from urllib.parse import urlsplit

REQUEST_ID: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="")
TRACE_ID: contextvars.ContextVar[str] = contextvars.ContextVar("trace_id", default="")
_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{8,64}$")
_counters: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}
_lock = threading.Lock()


def clean_id(value: str | None) -> str:
    return value if value and _ID_PATTERN.match(value) else uuid.uuid4().hex


def request_id() -> str:
    return REQUEST_ID.get()


def add_metric(name: str, value: float = 1.0, **labels: str) -> None:
    key = (name, tuple(sorted((k, str(v)) for k, v in labels.items())))
    with _lock:
        _counters[key] = _counters.get(key, 0.0) + value


def render_metrics() -> str:
    lines = []
    with _lock:
        items = sorted(_counters.items())
    for (name, labels), value in items:
        rendered = ",".join(f'{k}="{v}"' for k, v in labels)
        suffix = f"{{{rendered}}}" if rendered else ""
        lines.append(f"{name}{suffix} {value:g}")
    return "\n".join(lines) + "\n"


def _secret_values() -> list[str]:
    from bot.config import settings

    values = [settings.bot_token, settings.owner_analytics_secret, settings.ufs_internal_auth_key]
    try:
        values += [str(item.get("secret", "")) for item in json.loads(settings.crm_service_keys_json or "[]")]
    except (ValueError, TypeError):
        pass
    for url in (settings.crm_database_url, settings.redis_url):
        password = urlsplit(url or "").password
        if password:
            values.append(password)
    return sorted({value for value in values if value and len(value) >= 6}, key=len, reverse=True)


def redact(text: str) -> str:
    for secret in _secret_values():
        text = text.replace(secret, "***")
    return text


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": REQUEST_ID.get() or None,
            "trace_id": TRACE_ID.get() or None,
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return redact(json.dumps(payload, ensure_ascii=False))


def configure_logging(level: int = logging.INFO) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
