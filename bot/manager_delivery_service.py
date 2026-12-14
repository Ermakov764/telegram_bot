"""Shared delivery rules for manager panel and legacy API (audit CRM-03, CRM-26, CRM-27)."""
from __future__ import annotations

from bot.domain_errors import DomainError, ErrorCode

from bot.domain_validators import require


def material_allowed_for_delivery(app, key: str, item: dict, materials_meta: dict) -> bool:
    if item["category"] == "delivery":
        stage = item.get("stage")
        if stage is not None and stage != app.current_stage:
            return False
        return True
    if item["category"] != "material":
        return False
    meta = materials_meta.get(key, {})
    if meta.get("status") != "accepted":
        return False
    file_stage = meta.get("stage", "all")
    if file_stage in {"all", "shared"}:
        return True
    return file_stage == app.current_stage


def validate_delivery_catalog_ids(
    app,
    catalog: dict,
    submission: dict,
    ids: list[str],
    *,
    require_executor_indices: bool,
) -> list[int]:
    """Return executor result indices included in ids."""
    indices: list[int] = []
    materials_meta = app.manager_panel.get("materials", {})
    seen = set()
    for key in ids:
        require(key in catalog and key not in seen, "Файл недоступен", ErrorCode.NOT_FOUND)
        seen.add(key)
        item = catalog[key]
        if item["category"] == "result":
            require(item.get("submission_id") == submission["id"], "Выберите файлы текущей версии", ErrorCode.CONFLICT)
            review = submission.get("file_reviews", {}).get(str(item["index"]), {"state": "approved"})
            require(review["state"] == "approved", "Выдать можно только одобренный результат", ErrorCode.CONFLICT)
            indices.append(int(item["index"]))
        else:
            require(
                material_allowed_for_delivery(app, key, item, materials_meta),
                "Этот файл нельзя включить в результат",
                ErrorCode.CONFLICT,
            )
    if require_executor_indices:
        require(indices, "Выберите хотя бы один одобренный файл исполнителя", ErrorCode.VALIDATION_ERROR)
    return indices


def validate_legacy_delivery_indices(submission: dict, indices: list[int]) -> None:
    files = submission.get("files") or []
    reviews = submission.get("file_reviews") or {}
    for index in indices:
        if index < 0 or index >= len(files):
            raise DomainError(ErrorCode.BAD_REQUEST, "Файл не найден")
        if reviews:
            review = reviews.get(str(index), {"state": "new"})
            if review.get("state") != "approved":
                raise DomainError(ErrorCode.CONFLICT, "Выдать можно только одобренные файлы результата")
        elif submission.get("status") != "accepted":
            raise DomainError(ErrorCode.CONFLICT, "Выдать можно только одобренные файлы результата")


def manifest_record_file(manifest: dict, catalog_id: str, item: dict) -> None:
    files = manifest.setdefault("files", [])
    for row in files:
        if row.get("catalog_id") == catalog_id:
            return
    slot = len(files)
    files.append(
        {
            "slot": slot,
            "catalog_id": catalog_id,
            "file_id": item.get("file_id"),
            "name": item.get("name") or item.get("file_name") or "Файл",
            "kind": item.get("kind") or "document",
        }
    )


def customer_delivery_slots(submission: dict | None) -> list[dict]:
    if not submission:
        return []
    manifest = submission.get("delivery") or {}
    files = manifest.get("files")
    if isinstance(files, list) and files:
        return [row for row in files if row.get("file_id")]
    executor_files = submission.get("files") or []
    indices = submission.get("customer_delivered_indices") or []
    legacy = []
    for index in sorted({int(i) for i in indices if isinstance(i, int)}):
        if 0 <= index < len(executor_files) and executor_files[index].get("file_id"):
            item = executor_files[index]
            legacy.append(
                {
                    "slot": len(legacy),
                    "catalog_id": f"result:{index}",
                    "file_id": item["file_id"],
                    "name": item.get("name") or "Файл",
                    "kind": item.get("kind") or "document",
                }
            )
    return legacy


def customer_opened_slots(order) -> set[int]:
    return set(order.review_opened_slots or []) | set(order.review_opened_indices or [])
