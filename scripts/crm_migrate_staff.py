#!/usr/bin/env python3
"""Seed CRM staff roles from env MANAGER_/EXECUTOR_/UFS_ADMIN_ IDs (Wave C)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bot.config import settings  # noqa: E402
from bot.staff_registry import upsert_staff_role  # noqa: E402


def _env_ids(raw: str) -> list[int]:
    text = (raw or "").strip()
    if not text:
        return []
    return [int(x.strip()) for x in text.split(",") if x.strip()]


def main() -> int:
    if not (settings.crm_database_url or "").strip():
        print("SKIP: no CRM_DATABASE_URL")
        return 0
    roles = {
        "manager": _env_ids(settings.manager_telegram_ids),
        "executor": _env_ids(settings.executor_telegram_ids),
        "administrator": _env_ids(settings.admin_telegram_ids),
    }
    assigned: dict[int, str] = {}
    for role, ids in roles.items():
        for uid in ids:
            if uid in assigned and assigned[uid] != role:
                print(f"Конфликт ролей для Telegram ID {uid}: {assigned[uid]} и {role}")
                return 1
            assigned[uid] = role
    for role, ids in roles.items():
        for uid in ids:
            upsert_staff_role(telegram_id=uid, role=role, note="env seed")
    for uid in _env_ids(settings.ufs_admin_telegram_ids):
        upsert_staff_role(telegram_id=uid, role="ufs_admin", note="env seed")
    print("OK crm staff migrate")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
