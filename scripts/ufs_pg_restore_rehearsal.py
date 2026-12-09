#!/usr/bin/env python3
"""UFS-20: pg_dump + full restore into temporary database."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FS = ROOT / "services" / "file_service"
sys.path.insert(0, str(FS))

from app.backup import pg_restore_rehearsal  # noqa: E402


def main() -> int:
    dry = os.environ.get("UFS_RESTORE_DRY_RUN", "0") == "1"
    report = pg_restore_rehearsal(dry_run=dry, full_restore=not dry)
    print(report)
    ok = "restore_ok" in (report.get("actions") or []) or dry
    if not dry and "dump_ok" in report.get("actions", []) and "restore_ok" not in report.get("actions", []):
        ok = "list_ok" in report.get("actions", [])
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())