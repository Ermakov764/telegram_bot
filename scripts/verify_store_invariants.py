#!/usr/bin/env python3
"""Проверка store.json и инвариантов перед ручным тестом."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bot.storage import store  # noqa: E402
from bot.ui_compact import manager_app_kb  # noqa: E402
from bot.customer_dialogue import (  # noqa: E402
    customer_app_kb,
    customer_application_screen,
)


def main() -> None:
    errors: list[str] = []
    warnings: list[str] = []

    for app in store.applications.values():
        owner = store.application_claimed_by(app.id)
        if app.status == "awaiting_payment" and store.has_open_payment_verify(app.id):
            if owner is None:
                errors.append(
                    f"{app.id[:8]}: payment_verify open but no manager owner"
                )

        if app.status == "in_progress":
            if store.has_open_payment_verify(app.id):
                errors.append(f"{app.id[:8]}: in_progress but payment_verify still open")

        if app.status in ("awaiting_payment", "in_progress"):
            if owner is None:
                warnings.append(
                    f"{app.id[:8]}: {app.status} without claimed manager (sticky?)"
                )

        # smoke: клавиатуры строятся без исключений
        if app.status not in store._TERMINAL_APP_STATUSES:
            manager_app_kb(app.id, in_chat=False, manager_id=owner or 0)
            if app.customer_telegram_id:
                customer_app_kb(app.id)
                customer_application_screen(app.id, just_opened=True)

    # handlers import
    from bot.handlers import customer, manager  # noqa: F401

    if errors:
        print("FAIL:")
        for e in errors:
            print(" ", e)
        sys.exit(1)
    if warnings:
        print("WARNINGS:")
        for w in warnings:
            print(" ", w)
    print(f"OK: {len(store.applications)} applications, handlers import, keyboards build")


if __name__ == "__main__":
    main()
