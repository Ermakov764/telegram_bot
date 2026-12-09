#!/usr/bin/env python3
"""Idempotent legacy Telegram file_id → UFS version mapping (T98)."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bot.file_service_client import upload_bytes, ufs_enabled


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mapping_json", type=Path, help="[{scope_id, actor_id, name, raw_path, legacy_id}]")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not ufs_enabled():
        print("UFS_ENABLED required", file=sys.stderr)
        return 2
    rows = json.loads(args.mapping_json.read_text(encoding="utf-8"))
    report = {"imported": [], "skipped": [], "errors": []}
    for row in rows:
        raw = Path(row["raw_path"]).read_bytes()
        key = f"legacy:{row['legacy_id']}"
        digest = hashlib.sha256(raw).hexdigest()
        if args.dry_run:
            report["skipped"].append({"legacy_id": row["legacy_id"], "sha256": digest})
            continue
        try:
            version_id = upload_bytes(
                scope_id=row["scope_id"],
                actor_id=row["actor_id"],
                name=row["name"],
                raw=raw,
                idempotency_key=key,
                source="legacy_import",
            )
            report["imported"].append({"legacy_id": row["legacy_id"], "version_id": version_id, "sha256": digest})
        except Exception as exc:
            report["errors"].append({"legacy_id": row["legacy_id"], "error": str(exc)})
    out = ROOT / "Universal_File_Service_V1" / "tests" / "legacy_import_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Wrote", out)
    return 0 if not report["errors"] else 1


if __name__ == "__main__":
    sys.exit(main())