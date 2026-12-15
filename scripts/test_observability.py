#!/usr/bin/env python3
"""CRM API observability: health, readiness with PostgreSQL and Redis, metrics, request ids,
JSON logs, and no configured secret in any log line.

Needs CRM_DATABASE_URL (initialized) and REDIS_URL (a reachable Redis).
"""
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def fetch(url: str, headers: dict | None = None) -> tuple[int, str, dict]:
    request = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.read().decode("utf-8"), _lower(response.headers)
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8"), _lower(error.headers)


def _lower(headers) -> dict:
    return {key.lower(): value for key, value in headers.items()}


def wait_for(url: str, timeout: float = 90) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            fetch(url)
            return
        except Exception:
            time.sleep(0.5)
    raise AssertionError(f"CRM API did not start: {url}")


def main() -> None:
    if not os.environ.get("CRM_DATABASE_URL") or not os.environ.get("REDIS_URL"):
        raise SystemExit("CRM_DATABASE_URL and REDIS_URL are required")
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    bot_token = "123456789:" + secrets.token_urlsafe(30)
    service_secret = secrets.token_urlsafe(40)
    env = dict(os.environ)
    env.update({
        "BOT_TOKEN": bot_token,
        "WEBAPP_HOST": "127.0.0.1",
        "WEBAPP_PORT": str(port),
        "WEBAPP_LISTEN": "1",
        "WEBAPP_NGROK_AUTO": "0",
        "CRM_SERVICE_KEYS_JSON": json.dumps([{
            "kid": "tg-obs", "service": "telegram-service", "secret": service_secret,
            "scopes": ["identity.read"],
        }]),
    })
    log = tempfile.NamedTemporaryFile("w+", suffix="-observability.log", delete=False)
    api = subprocess.Popen([sys.executable, "-m", "bot.crm_api_main"], cwd=ROOT, env=env,
                           stdout=log, stderr=subprocess.STDOUT)
    try:
        wait_for(base + "/health")

        status, body, _ = fetch(base + "/health")
        assert status == 200 and json.loads(body) == {"status": "ok"}, body
        print("OK: liveness endpoint answers without touching dependencies")

        status, body, _ = fetch(base + "/ready")
        report = json.loads(body)
        assert status == 200 and report["checks"] == {"postgres": "ok", "redis": "ok"}, report
        print("OK: readiness checks PostgreSQL and Redis")

        status, body, headers = fetch(base + "/internal/v1/identity/me",
                                      headers={"X-Request-Id": "req-obs-0001"})
        error = json.loads(body)["error"]
        assert status == 401 and error["code"] == "missing_service_auth", body
        assert error["request_id"] == "req-obs-0001" and headers.get("x-request-id") == "req-obs-0001", (
            error, headers.get("x-request-id"))
        print("OK: request id is propagated into the error envelope and response header")

        status, metrics, _ = fetch(base + "/metrics")
        assert status == 200
        for name in ("http_requests_total", "service_auth_denied_total", "crm_lock_acquisitions_total",
                     "crm_lock_wait_seconds_total"):
            assert name in metrics, (name, metrics[:500])
        print("OK: metrics export request, authentication and CRM lock counters")
    finally:
        api.kill()
        api.wait(timeout=30)
        log.close()

    lines = [line for line in Path(log.name).read_text(encoding="utf-8").splitlines() if line.strip()]
    assert lines, "no log output"
    parsed = 0
    for line in lines:
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            raise AssertionError(f"log line is not JSON: {line[:200]}")
        parsed += 1
        assert "level" in record and "message" in record, record
    content = "\n".join(lines)
    assert bot_token not in content, "bot token leaked into logs"
    assert service_secret not in content, "service key secret leaked into logs"
    assert any('"request_id": "req-obs-0001"' in line for line in lines), "request id missing from logs"
    print(f"OK: {parsed} log lines are JSON; no bot token or service secret appears in logs")


if __name__ == "__main__":
    main()
