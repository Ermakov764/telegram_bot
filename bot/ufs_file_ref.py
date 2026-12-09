"""Helpers for UFS-backed file_id placeholders in CRM."""

from __future__ import annotations

UFS_PREFIX = "ufs:"


def ufs_file_id(version_id: str) -> str:
    return f"{UFS_PREFIX}{version_id}"


def ufs_version_from_file_id(file_id: str) -> str | None:
    if not file_id or not file_id.startswith(UFS_PREFIX):
        return None
    vid = file_id[len(UFS_PREFIX) :].strip()
    return vid or None


def resolve_ufs_version_for_application_file(app, file_id: str) -> str | None:
    """Find UFS version_id for a file_id listed in application_files."""
    from bot.payment_receipt_util import receipt_file_entries

    vid = ufs_version_from_file_id(file_id)
    if vid:
        return vid
    if isinstance(getattr(app, "payment_receipt", None), dict):
        for pr in receipt_file_entries(app.payment_receipt):
            if pr.get("file_id") == file_id and pr.get("ufs_version_id"):
                return str(pr["ufs_version_id"])
    for item in (getattr(app, "manager_panel", None) or {}).get("files") or []:
        if item.get("file_id") == file_id or item.get("id") == file_id:
            if item.get("ufs_version_id"):
                return str(item["ufs_version_id"])
    return None