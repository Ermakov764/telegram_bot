"""Invalidate manager mini-app snapshots after external-side changes."""

from __future__ import annotations


def touch_manager_panel_feed() -> None:
    try:
        from bot.manager_panel import bump_panel_sequence

        bump_panel_sequence()
    except Exception:
        pass