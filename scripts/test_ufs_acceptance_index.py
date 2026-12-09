#!/usr/bin/env python3
"""Maps ACCEPTANCE.md scenarios to automation status (run report, not pass/fail)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ACCEPTANCE = ROOT / "Universal_File_Service_V1" / "tests" / "ACCEPTANCE.md"

AUTOMATED_PREFIXES = {
    "T04": "scripts/test_ufs_smoke.py (idempotency partial)",
    "T11": "services/file_service/app/security/mime.py",
    "T12": "domain complete_upload + scanner",
    "T13": "SCAN_UNAVAILABLE fail-closed",
    "T21": "blob dedup",
    "T36": "spreadsheet processor",
    "T40": "text processor",
    "T41": "archive processor",
    "T46": "diff job",
    "T44": "ocr processor",
    "T49": "GET /search",
}


def main():
    text = ACCEPTANCE.read_text(encoding="utf-8")
    ids = re.findall(r"\|\s*(T\d{2})\s*\|", text)
    for tid in ids:
        note = AUTOMATED_PREFIXES.get(tid, "manual / not automated yet")
        print(f"{tid}: {note}")
    print(f"Total scenarios: {len(ids)}")


if __name__ == "__main__":
    main()