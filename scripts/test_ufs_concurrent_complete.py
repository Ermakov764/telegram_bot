#!/usr/bin/env python3
"""UFS-02: 20× concurrent complete on one multipart session → single version_id."""

from __future__ import annotations

import os
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from ufs_http_probe import ufs_request_headers  # noqa: E402

BASE = os.environ.get("UFS_BASE_URL", "http://127.0.0.1:8090").rstrip("/")
TOKEN = os.environ.get("UFS_INTERNAL_AUTH_KEY", "dev-internal-key")
WORKERS = int(os.environ.get("UFS_CONCURRENT_COMPLETE", "20"))


def main() -> int:
    try:
        from ufs_http_probe import ufs_ready
    except ImportError:
        print("SKIP: ufs_http_probe missing")
        return 0
    if not ufs_ready(BASE, token=TOKEN):
        print("SKIP: UFS offline")
        return 0

    import httpx

    scope = f"stress-{uuid.uuid4().hex[:8]}"
    raw = (b"chunk-" + uuid.uuid4().hex.encode()) * 120_000
    headers = ufs_request_headers(scope_id=scope, token=TOKEN, extra={"Idempotency-Key": uuid.uuid4().hex})
    body = {
        "scope_id": scope,
        "actor_id": "stress",
        "name": "stress.bin",
        "size_bytes": len(raw),
        "source": "stress",
    }
    c = httpx.Client(timeout=120.0, base_url=BASE, headers={"X-File-Service-Token": TOKEN})
    cr = c.post("/internal/v1/uploads", json=body, headers=headers)
    if cr.status_code != 201:
        print(f"FAIL create {cr.status_code} {cr.text[:200]}")
        return 1
    uid = cr.json()["upload_id"]
    chunk = int(cr.json().get("chunk_size") or len(raw))
    off = 0
    part = 0
    while off < len(raw):
        piece = raw[off : off + chunk]
        pr = c.put(
            f"/internal/v1/uploads/{uid}/parts/{part}",
            content=piece,
            headers=ufs_request_headers(scope_id=scope, token=TOKEN),
        )
        if pr.status_code >= 400:
            print(f"FAIL part {part} {pr.status_code}")
            return 1
        off += len(piece)
        part += 1

    lock = threading.Lock()
    version_ids: list[str] = []
    errors: list[str] = []

    def complete_once() -> None:
        client = httpx.Client(timeout=180.0, base_url=BASE, headers={"X-File-Service-Token": TOKEN})
        try:
            resp = client.post(
                f"/internal/v1/uploads/{uid}/complete",
                headers=ufs_request_headers(scope_id=scope, token=TOKEN),
            )
            if resp.status_code == 503:
                errors.append("scan_unavailable")
                return
            if resp.status_code not in {200, 202}:
                errors.append(f"http_{resp.status_code}")
                return
            vid = resp.json().get("version_id")
            if vid:
                with lock:
                    version_ids.append(vid)
        except Exception as exc:
            errors.append(str(exc)[:80])
        finally:
            client.close()

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = [pool.submit(complete_once) for _ in range(WORKERS)]
        for f in as_completed(futures):
            f.result()

    unique = set(version_ids)
    if len(unique) != 1:
        print(f"FAIL expected 1 version_id, got {len(unique)} from {len(version_ids)} successes errors={errors[:5]}")
        return 1
    vid = unique.pop()
    dl = c.get(f"/internal/v1/versions/{vid}/original", headers=ufs_request_headers(scope_id=scope, token=TOKEN))
    if dl.status_code != 200 or dl.content != raw:
        print(f"FAIL bytes mismatch status={dl.status_code} len={len(dl.content)}")
        return 1
    print(f"OK concurrent_complete workers={WORKERS} version_id={vid}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())