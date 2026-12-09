"""Persist manager panel feed sequence across restarts (audit CRM-21, transitional)."""
from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

_FEED_PATH = Path(__file__).resolve().parent.parent / "data" / "panel_feed.json"


def load_feed_state() -> tuple[int, str]:
    try:
        raw = json.loads(_FEED_PATH.read_text(encoding="utf-8"))
        sequence = int(raw.get("sequence") or 0)
        epoch = str(raw.get("epoch") or uuid4().hex)
        return sequence, epoch
    except (OSError, ValueError, TypeError):
        epoch = uuid4().hex
        _save_feed_state(0, epoch)
        return 0, epoch


def _save_feed_state(sequence: int, epoch: str) -> None:
    _FEED_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = _FEED_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps({"sequence": sequence, "epoch": epoch}, ensure_ascii=False), encoding="utf-8")
    tmp.replace(_FEED_PATH)


def bump_persisted_sequence(current: int, epoch: str) -> int:
    nxt = current + 1
    _save_feed_state(nxt, epoch)
    return nxt