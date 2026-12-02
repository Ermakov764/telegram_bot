"""Нормализация чека оплаты (1–3 файла)."""

from __future__ import annotations

from typing import Any


def receipt_file_entries(receipt: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(receipt, dict):
        return []
    extra = receipt.get("files")
    if isinstance(extra, list) and extra:
        out: list[dict[str, Any]] = []
        for item in extra:
            if isinstance(item, dict) and item.get("file_id"):
                out.append(item)
        if out:
            return out
    if receipt.get("file_id"):
        return [receipt]
    return []


def receipt_summary_name(receipt: dict[str, Any] | None) -> str | None:
    entries = receipt_file_entries(receipt)
    if not entries:
        return None
    if len(entries) == 1:
        return str(entries[0].get("name") or "чек")
    names = [str(x.get("name") or "файл") for x in entries]
    if len(names) <= 2:
        return ", ".join(names)
    return f"{names[0]}, {names[1]} +{len(names) - 2}"


def make_receipt_bundle(file_records: list[dict[str, Any]]) -> dict[str, Any]:
    if not file_records:
        raise ValueError("empty receipt")
    primary = dict(file_records[0])
    if len(file_records) == 1:
        return primary
    bundle = dict(primary)
    bundle["files"] = [dict(x) for x in file_records]
    bundle["name"] = receipt_summary_name(bundle) or primary.get("name") or "чек"
    return bundle