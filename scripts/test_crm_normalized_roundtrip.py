#!/usr/bin/env python3
"""CRM normalized tables roundtrip (sqlite in-memory if CRM_DATABASE_URL unset)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("CRM_DATABASE_URL", "sqlite+pysqlite:///:memory:")
os.environ["CRM_NORMALIZED_STORE"] = "1"

from bot.crm_entities import load_payload, sync_payload  # noqa: E402


def main() -> int:
    sample = {
        "roles": {"1": "manager"},
        "applications": [
            {
                "id": "app-test-1",
                "customer_telegram_id": 42,
                "status": "quoted",
                "work_type_code": "t",
                "work_type_name": "T",
                "topic": "hi",
            }
        ],
        "orders": [],
        "work_tasks": [],
        "manager_inbox": [],
        "manager_notifications": [
            {
                "id": "event-1",
                "key": "customer:app-test-1:msg-1",
                "application_id": "app-test-1",
                "text": "Клиент написал",
                "sent_to": [7],
            }
        ],
        "customer_inbox": {},
    }
    sync_payload(sample)
    loaded = load_payload()
    assert loaded and len(loaded["applications"]) == 1
    assert loaded["applications"][0]["id"] == "app-test-1"
    assert loaded["manager_notifications"][0]["key"] == "customer:app-test-1:msg-1"
    assert loaded["manager_notifications"][0]["sent_to"] == [7]
    print("OK crm normalized roundtrip")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())