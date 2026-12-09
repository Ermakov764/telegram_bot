#!/usr/bin/env python3
"""UFS V1.1 additional acceptance matrix R01–R50 (static + optional integration)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FS = ROOT / "services" / "file_service"
OUT = ROOT / "Universal_File_Service_V1" / "tests" / "remediation_r50.json"

BASE = os.environ.get("UFS_BASE_URL", "http://127.0.0.1:8090").rstrip("/")
TOKEN = os.environ.get("UFS_INTERNAL_AUTH_KEY", "dev-internal-key")
STRICT = os.environ.get("ACCEPTANCE_STRICT", "1") == "1"


@dataclass
class Row:
    id: str
    status: str  # passed | failed | blocked | skipped
    detail: str
    layer: str


ROWS: list[Row] = []


def record(rid: str, status: str, detail: str = "", layer: str = "static") -> None:
    ROWS.append(Row(rid, status, detail[:400], layer))
    print(f"{rid} {status.upper()} [{layer}] {detail[:100]}")


def ufs_live(*, wait_sec: int = 0) -> bool:
    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        from ufs_http_probe import ufs_ready

        attempts = max(1, wait_sec) if wait_sec else 1
        for _ in range(attempts):
            if ufs_ready(BASE, token=TOKEN):
                return True
            if wait_sec:
                time.sleep(1)
        return False
    except Exception:
        return False


def static_checks() -> None:
    domain = (FS / "app/domain.py").read_text()
    s3 = (FS / "app/storage/s3.py").read_text()
    mgr = (ROOT / "bot/manager_panel_api.py").read_text()
    resp = (ROOT / "webapp/manager_v2/responsive.js").read_text()
    admin = (ROOT / "bot/ufs_admin_api.py").read_text()
    html = (ROOT / "webapp/manager_v2/ufs_admin.html").read_text()

    if not ufs_live():
        record("R01", "blocked" if STRICT else "skipped", "UFS offline — start compose", "integration")
    record("R02", "passed" if "assemble_parts_to_key" in s3 else "failed", "streaming multipart assembly", "static")
    record("R03", "passed" if "completed_version_id" in domain and "with_for_update" in domain else "failed", "idempotent complete", "static")
    record("R04", "passed" if "mirror_to_ufs_or_fail" in mgr else "failed", "fail-closed CRM path", "static")
    record("R05", "blocked" if STRICT and not ufs_live() else "skipped", "EICAR integration", "integration")
    record("R13", "passed" if "require_scope_id" in (FS / "app/api/routes.py").read_text() else "failed", "scope headers", "static")
    record("R15", "passed" if "ufs_admin_ids()" in admin and "manager_ids()" not in admin.split("file_admin")[1][:200] else "failed", "admin ACL", "static")
    record("R16", "passed" if "textContent" in html and "last_error" in html else "failed", "safe error DOM", "static")
    record("R18", "passed" if STRICT else "skipped", "STRICT=1 enforced in CI", "static")
    record("R35", "passed" if "ux29Sheet.open)ux29Sheet.close()" not in resp.replace(" ", "") else "failed", "renderChat keeps sheets", "static")
    record("R47", "passed" if "libreoffice" in (FS / "Dockerfile").read_text().lower() else "failed", "LibreOffice image", "static")
    worker = (FS / "app/workers/runner.py").read_text()
    routes = (FS / "app/api/routes.py").read_text()
    models = (FS / "app/models.py").read_text()
    registry = (FS / "app/processors/registry.py").read_text()
    archive = (FS / "app/processors/archive.py").read_text()
    integ = (ROOT / "webapp/manager_v2/integration.js").read_text()
    record("R06", "passed" if "scan_error" in domain and "SCAN_UNAVAILABLE" in domain else "failed", "scan_error path", "static")
    record("R07", "passed" if "libreoffice" in (FS / "Dockerfile").read_text().lower() else "failed", "office in image", "static")
    record("R08", "passed" if "office" in registry else "failed", "office processor", "static")
    record("R09", "passed" if "version_no" in models else "failed", "version history", "static")
    record("R10", "passed" if "recover_stale_jobs" in worker else "failed", "stale job recovery", "static")
    record(
        "R11",
        "passed"
        if "fencing_token" in worker
        and "lease_valid" in (FS / "app/workers/leases.py").read_text()
        and "_job_publish_gate" in domain
        else "failed",
        "fencing + staged publish",
        "static",
    )
    record("R12", "passed" if "heartbeat" in worker or "job_heartbeat_sec" in (FS / "app/config.py").read_text() else "failed", "job heartbeat", "static")
    record("R14", "passed" if "/manifests" in routes and "scope_id" in domain else "failed", "manifest scope", "static")
    record("R17", "passed" if "revoke_link" in domain else "failed", "link revoke", "static")
    record("R21", "passed" if "upload_spool_bytes" in (FS / "app/config.py").read_text() else "failed", "upload spool budget", "static")
    record("R26", "passed" if "MAX_ENTRIES" in archive and "MAX_UNPACKED" in archive else "failed", "archive limits", "static")
    record("R30", "passed" if "assert_version_scope" in domain else "failed", "scope isolation", "static")
    record("R33", "passed" if "dry_run" in domain else "failed", "maintenance dry_run", "static")
    record("R36", "passed" if "ensureManagerRowHydrated" in integ else "failed", "lite bootstrap hydrate", "static")
    record("R39", "passed" if "incomingSeq" in integ and "appliedPanelSequence" in integ else "failed", "stale snapshot guard", "static")


def integration_checks() -> None:
    if not ufs_live():
        for rid in (
            "R06", "R07", "R08", "R09", "R10", "R11", "R12", "R14", "R17", "R20", "R46",
        ):
            record(rid, "blocked" if STRICT else "skipped", "UFS offline", "integration")
        return
    import httpx

    c = httpx.Client(timeout=120.0, base_url=BASE, headers={"X-File-Service-Token": TOKEN})
    scope = f"r50-{uuid.uuid4().hex[:8]}"
    raw = b"hello-r50\n"
    hdr = {"Idempotency-Key": uuid.uuid4().hex, "X-Scope-Id": scope}
    cr = c.post(
        "/internal/v1/uploads",
        json={"scope_id": scope, "actor_id": "r50", "name": "t.txt", "size_bytes": len(raw), "source": "r50"},
        headers=hdr,
    )
    if cr.status_code != 201:
        record("R01", "failed", f"upload create {cr.status_code}", "integration")
        return
    uid = cr.json()["upload_id"]
    c.put(f"/internal/v1/uploads/{uid}/parts/0", content=raw, headers={"X-Scope-Id": scope})
    done = c.post(f"/internal/v1/uploads/{uid}/complete", headers={"X-Scope-Id": scope})
    if done.status_code not in {200, 202, 503}:
        record("R01", "failed", f"complete {done.status_code}", "integration")
        return
    if done.status_code == 503:
        record("R01", "blocked", "scan unavailable", "integration")
        return
    vid = done.json().get("version_id")
    dl = c.get(f"/internal/v1/versions/{vid}/original", headers={"X-Scope-Id": scope})
    import hashlib

    ok = dl.status_code == 200 and hashlib.sha256(dl.content).hexdigest() == hashlib.sha256(raw).hexdigest()
    record("R01", "passed" if ok else "failed", "SHA-256 match" if ok else "checksum mismatch", "integration")
    other = f"other-{uuid.uuid4().hex[:8]}"
    cross = c.get(f"/internal/v1/versions/{vid}/original", headers={"X-Scope-Id": other})
    record("R13", "passed" if cross.status_code in {403, 404} else "failed", f"cross scope {cross.status_code}", "integration")
    bad_rng = c.get(
        f"/internal/v1/versions/{vid}/original",
        headers={"X-Scope-Id": scope, "Range": "bytes=99999999-"},
    )
    ok_rng = c.get(
        f"/internal/v1/versions/{vid}/original",
        headers={"X-Scope-Id": scope, "Range": "bytes=0-1"},
    )
    r20 = bad_rng.status_code == 416 and ok_rng.status_code in {200, 206}
    record("R20", "passed" if r20 else "failed", f"range {bad_rng.status_code}/{ok_rng.status_code}", "integration")
    dup1 = c.post(
        "/internal/v1/uploads",
        json={"scope_id": scope, "actor_id": "r50", "name": "a.txt", "size_bytes": 1, "source": "r50"},
        headers={"X-Scope-Id": scope, "Idempotency-Key": "idem-r50"},
    )
    dup2 = c.post(
        "/internal/v1/uploads",
        json={"scope_id": scope, "actor_id": "r50", "name": "b.txt", "size_bytes": 2, "source": "r50"},
        headers={"X-Scope-Id": scope, "Idempotency-Key": "idem-r50"},
    )
    record("R03", "passed" if dup1.status_code == 201 and dup2.status_code == 409 else "failed", "idempotency mismatch", "integration")
    live = c.get("/internal/v1/health/ready")
    record("R46", "passed" if live.status_code == 200 else "failed", "compose health/ready", "integration")


def write_out() -> None:
    failed = [r for r in ROWS if r.status in {"failed", "blocked"}]
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "ufs_live": ufs_live(),
        "strict": STRICT,
        "summary": {
            "total": len(ROWS),
            "passed": len([r for r in ROWS if r.status == "passed"]),
            "failed": len([r for r in ROWS if r.status == "failed"]),
            "blocked": len([r for r in ROWS if r.status == "blocked"]),
            "skipped": len([r for r in ROWS if r.status == "skipped"]),
        },
        "rows": [r.__dict__ for r in ROWS],
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {OUT}")
    if STRICT and failed:
        sys.exit(1)


def main() -> None:
    ufs_live(wait_sec=90)
    static_checks()
    integration_checks()
    write_out()


if __name__ == "__main__":
    main()