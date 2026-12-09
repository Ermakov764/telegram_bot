#!/usr/bin/env python3
"""Import data/store.json into normalized CRM tables."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("CRM_NORMALIZED_STORE", "1")

from bot.config import settings  # noqa: E402
from bot.crm_entities import sync_payload  # noqa: E402


def main() -> int:
    if not (settings.crm_database_url or "").strip():
        print("Set CRM_DATABASE_URL")
        return 1
    path = ROOT / "data" / "store.json"
    if not path.is_file():
        print(f"Missing {path}")
        return 1
    payload = json.loads(path.read_text(encoding="utf-8"))
    sync_payload(payload)
    print(
        f"OK normalized: apps={len(payload.get('applications', []))} "
        f"orders={len(payload.get('orders', []))} tasks={len(payload.get('work_tasks', []))}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())