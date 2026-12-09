"""stdlib probe for UFS readiness (no httpx required)."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request


def ufs_token() -> str:
    return os.environ.get("UFS_INTERNAL_AUTH_KEY", "dev-internal-key")


def ufs_request_headers(*, scope_id: str | None = None, token: str | None = None, extra: dict | None = None) -> dict:
    hdr = {"X-File-Service-Token": token or ufs_token()}
    if scope_id:
        hdr["X-Scope-Id"] = scope_id
    if extra:
        hdr.update(extra)
    return hdr


def ufs_ready(base_url: str, *, token: str | None = None, timeout: float = 5.0) -> bool:
    base = base_url.rstrip("/")
    headers = {}
    if token:
        headers["X-File-Service-Token"] = token
    for path in ("/internal/v1/health/live", "/internal/v1/health/ready"):
        req = urllib.request.Request(f"{base}{path}", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status != 200:
                    return False
        except (urllib.error.URLError, TimeoutError):
            return False
    return True


def get_json(base_url: str, path: str, *, token: str, scope_id: str | None = None, timeout: float = 30.0) -> tuple[int, dict]:
    base = base_url.rstrip("/")
    headers = {"X-File-Service-Token": token, "Accept": "application/json"}
    if scope_id:
        headers["X-Scope-Id"] = scope_id
    req = urllib.request.Request(f"{base}{path}", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
            return resp.status, json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(body) if body else {}
        except json.JSONDecodeError:
            payload = {"raw": body}
        return exc.code, payload