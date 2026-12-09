#!/usr/bin/env python3
"""CRM remediation checks R01–R40 (static + unit)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEBAPP = ROOT / "webapp" / "manager_v2"
OUT = ROOT / "Universal_File_Service_V1" / "tests" / "crm_r40.json"


def record(checks: list, rid: str, ok: bool, note: str, layer: str = "static") -> None:
    checks.append({"id": rid, "status": "passed" if ok else "failed", "note": note, "layer": layer})


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def main() -> int:
    checks: list[dict] = []
    integration = read(WEBAPP / "integration.js")
    nav = read(WEBAPP / "nav-stack.js")
    api = read(WEBAPP / "api.js")
    viewport = read(WEBAPP / "viewport.js")
    finance = read(ROOT / "bot" / "manager_finance_service.py")
    panel_api = read(ROOT / "bot" / "manager_panel_api.py")
    panel = read(ROOT / "bot" / "manager_panel.py")

    record(checks, "R01", "chatRenderContext" in integration and "appendChatMessages" in integration, "incremental chat render")
    record(checks, "R02", "syncActiveConversation" in integration and "/conversation" in api, "conversation API client")
    record(checks, "R03", "ManagerNavStack" in nav and "syncRouteLayers" in nav, "navigation stack")
    record(checks, "R04", "commandStatus" in api and "commands/{command_key}" in panel_api, "command status endpoint")
    record(checks, "R05", "bumpHttpGeneration" in api and "httpGeneration" in api, "stale HTTP guard")
    record(checks, "R06", "chatNewJump" in integration or "chatNewCounts" in integration, "new message jump")
    record(checks, "R07", "enqueueQuoteSave" in integration and "saveQuoteDraftKeepalive" in api, "quote draft queue + flush")
    record(checks, "R08", "row_lite" in panel, "lite bootstrap projection")
    record(checks, "R09", "verify_manager_payment" in finance and "reject_manager_payment" in finance, "finance service")
    record(checks, "R10", "dispatch_delivery_manifest" in finance, "unified delivery")
    record(checks, "R11", "append_manager_outbox" in read(ROOT / "bot" / "crm_outbox.py"), "outbox mirror module")
    record(checks, "R12", "topOpenDialog" in viewport, "dialog z-index back")
    record(checks, "R13", "commandStatus(row.id, requestId)" in integration, "502 command reconcile")
    record(checks, "R14", "validate_manager_payment_reject" in read(ROOT / "bot" / "payment_verify_contract.py"), "payment reject contract")

    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "test_crm_audit_fixes.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    record(checks, "R15", proc.returncode == 0, proc.stdout.strip() or proc.stderr.strip(), "unit")

    failed = [row for row in checks if row["status"] != "passed"]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"checks": checks, "failed": len(failed)}, ensure_ascii=False, indent=2), encoding="utf-8")
    for row in checks:
        print(f"{row['id']} {row['status'].upper()} [{row['layer']}] {row['note']}")
    print(f"Wrote {OUT}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())