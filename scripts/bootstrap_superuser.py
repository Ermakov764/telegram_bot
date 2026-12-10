#!/usr/bin/env python3
"""One-time CRM owner bootstrap using SUPERUSER_TELEGRAM_ID."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot.config import settings
from bot.staff_access import StaffAccessError, bootstrap_owner


def main() -> int:
    raw = settings.superuser_telegram_id.strip()
    if not raw.isdigit():
        print("Задайте SUPERUSER_TELEGRAM_ID в .env")
        return 2
    try:
        bootstrap_owner(int(raw))
    except StaffAccessError as exc:
        print(exc.message)
        return 1
    print("Владелец назначен. Откройте /start и выберите режим «Суперпользователь».")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
