"""Lightweight entity versions for optimistic checks (audit CRM-41, transitional)."""
from __future__ import annotations

from bot.storage import utc_now_iso


def bump_entity_version(meta: dict, key: str) -> int:
    versions = meta.setdefault("entity_versions", {})
    versions[key] = int(versions.get(key) or 0) + 1
    versions[f"{key}_at"] = utc_now_iso()
    return versions[key]