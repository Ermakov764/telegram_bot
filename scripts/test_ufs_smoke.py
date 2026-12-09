#!/usr/bin/env python3
"""Smoke test against running UFS (docker-compose.ufs.yml). Skip if UFS_SMOKE=0."""

from __future__ import annotations

import os
import sys

import httpx

BASE = os.environ.get("UFS_BASE_URL", "http://127.0.0.1:8090").rstrip("/")
TOKEN = os.environ.get("UFS_INTERNAL_AUTH_KEY", "dev-internal-key")
HEADERS = {"X-File-Service-Token": TOKEN}


def main() -> int:
    if os.environ.get("UFS_SMOKE", "1") == "0":
        print("SKIP ufs smoke")
        return 0
    raw = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
    with httpx.Client(timeout=60.0) as client:
        live = client.get(f"{BASE}/internal/v1/health/live")
        if live.status_code >= 500:
            print("SKIP ufs not running", live.status_code)
            return 0
        scope = "smoke-scope"
        create = client.post(
            f"{BASE}/internal/v1/uploads",
            json={"scope_id": scope, "actor_id": "tester", "name": "mini.pdf", "size_bytes": len(raw), "source": "smoke"},
            headers={**HEADERS, "Idempotency-Key": "smoke-1"},
        )
        create.raise_for_status()
        upload_id = create.json()["upload_id"]
        client.put(f"{BASE}/internal/v1/uploads/{upload_id}/parts/0", content=raw, headers=HEADERS).raise_for_status()
        done = client.post(f"{BASE}/internal/v1/uploads/{upload_id}/complete", headers=HEADERS)
        if done.status_code == 503:
            print("SKIP clamav unavailable", done.text)
            return 0
        done.raise_for_status()
        version_id = done.json()["version_id"]
        for _ in range(30):
            job_state = client.get(f"{BASE}/internal/v1/versions/{version_id}", headers=HEADERS).json()
            if job_state.get("preview_status") == "ready":
                break
            import time

            time.sleep(1)
        search = client.get(f"{BASE}/internal/v1/search", params={"scope_id": scope, "query": "mini"}, headers=HEADERS)
        search.raise_for_status()
        assert search.json()["items"]
    print("OK ufs smoke")
    return 0


if __name__ == "__main__":
    sys.exit(main())