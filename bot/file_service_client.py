"""Internal HTTP client for Universal File Service (UFS)."""

from __future__ import annotations

from bot.config import settings
from bot.ufs_client import FileServiceError, UfsClient


def _client() -> UfsClient:
    return UfsClient(
        settings.ufs_base_url,
        settings.ufs_internal_auth_key,
    )


def ufs_enabled() -> bool:
    return bool(settings.ufs_enabled and settings.ufs_base_url and settings.ufs_internal_auth_key)


def upload_bytes(
    *,
    scope_id: str,
    actor_id: str,
    name: str,
    raw: bytes,
    idempotency_key: str,
    source: str = "crm",
    target_file_id: str | None = None,
) -> str:
    if not ufs_enabled():
        raise FileServiceError("DISABLED", "UFS отключён")
    return _client().upload(
        scope_id=scope_id,
        actor_id=actor_id,
        name=name,
        raw=raw,
        idempotency_key=idempotency_key,
        source=source,
        target_file_id=target_file_id,
    )


def fetch_version(version_id: str, scope_id: str) -> dict:
    return _client().request_json(
        "GET",
        f"/internal/v1/versions/{version_id}",
        scope_id=scope_id,
        error_code="FILE_NOT_FOUND",
    )


def fetch_derivatives(version_id: str, scope_id: str) -> dict:
    return _client().request_json(
        "GET",
        f"/internal/v1/versions/{version_id}/derivatives",
        scope_id=scope_id,
        error_code="FILE_NOT_FOUND",
    )


def fetch_original(version_id: str, scope_id: str) -> tuple[bytes, str]:
    return _client().request_bytes(
        f"/internal/v1/versions/{version_id}/original",
        scope_id=scope_id,
    )


def _ufs_json(
    method: str,
    path: str,
    scope_id: str,
    *,
    params: dict | None = None,
    json_body: dict | list | None = None,
) -> dict:
    if not ufs_enabled():
        raise FileServiceError("DISABLED", "UFS отключён")
    return _client().request_json(
        method,
        path,
        scope_id=scope_id,
        params=params,
        json_body=json_body,
    )


def list_version_sheets(version_id: str, scope_id: str) -> dict:
    return _ufs_json("GET", f"/internal/v1/versions/{version_id}/sheets", scope_id)


def fetch_sheet_cells(
    version_id: str,
    scope_id: str,
    sheet_id: str,
    *,
    row: int = 0,
    rows: int = 100,
    col: int = 0,
    cols: int = 30,
) -> dict:
    # UFS returns cells + next_cursor for row paging (SCREEN_MAP S06).
    return _ufs_json(
        "GET",
        f"/internal/v1/versions/{version_id}/sheets/{sheet_id}/cells",
        scope_id,
        params={"row": row, "rows": rows, "col": col, "cols": cols},
    )


def ufs_search(scope_id: str, query: str, *, mode: str = "metadata", cursor: int = 0, limit: int = 50) -> dict:
    return _ufs_json(
        "GET",
        "/internal/v1/search",
        scope_id,
        params={"scope_id": scope_id, "query": query, "mode": mode, "cursor": cursor, "limit": limit},
    )


def _ufs_json_post_no_scope(path: str, body: dict) -> dict:
    if not ufs_enabled():
        raise FileServiceError("DISABLED", "UFS отключён")
    return _client().request_json("POST", path, json_body=body)


def ufs_completeness_check(items: list[dict], requirements: list[dict]) -> dict:
    return _ufs_json_post_no_scope("/internal/v1/completeness", {"items": items, "requirements": requirements})


def list_versions_by_version(version_id: str, scope_id: str, *, cursor: int = 0, limit: int = 50) -> dict:
    descriptor = fetch_version(version_id, scope_id)
    file_id = descriptor.get("file_id")
    if not file_id:
        raise FileServiceError("FILE_NOT_FOUND", "file_id отсутствует")
    return _ufs_json(
        "GET",
        f"/internal/v1/files/{file_id}/versions",
        scope_id,
        params={"cursor": cursor, "limit": limit},
    )


def start_diff(scope_id: str, version_a: str, version_b: str, *, kind: str = "text") -> dict:
    return _ufs_json(
        "POST",
        "/internal/v1/diff",
        scope_id,
        json_body={"scope_id": scope_id, "version_a": version_a, "version_b": version_b, "kind": kind},
    )


def fetch_job(job_id: str) -> dict:
    return _ufs_json("GET", f"/internal/v1/jobs/{job_id}", "")


def diff_metadata(version_b: str, scope_id: str) -> dict | None:
    for item in fetch_derivatives(version_b, scope_id).get("items") or []:
        if item.get("kind") == "diff" and item.get("state") == "ready":
            return item.get("metadata") or {}
    return None


def create_manifest(scope_id: str, business_ref: str, items: list[dict]) -> dict:
    return _ufs_json(
        "POST",
        "/internal/v1/manifests",
        scope_id,
        json_body={"scope_id": scope_id, "business_ref": business_ref, "items": items},
    )


def get_manifest(manifest_id: str) -> dict:
    return _ufs_json("GET", f"/internal/v1/manifests/{manifest_id}", "")


def enqueue_manifest_zip(manifest_id: str, scope_id: str) -> dict:
    return _ufs_json("POST", f"/internal/v1/manifests/{manifest_id}/zip", scope_id)


def fetch_derivative_bytes(version_id: str, scope_id: str, kind: str) -> tuple[bytes, str]:
    derivatives = fetch_derivatives(version_id, scope_id)
    target_id = None
    for item in derivatives.get("items") or []:
        if item.get("kind") == kind and item.get("state") == "ready":
            target_id = item.get("id")
            break
    if not target_id:
        raise FileServiceError("DERIVATIVE_NOT_READY", f"Производный объект {kind} не готов")
    return _client().request_bytes(
        f"/internal/v1/derivatives/{target_id}/content",
        scope_id=scope_id,
    )


def build_preview_from_ufs(version_id: str, name: str, scope_id: str, catalog_file_id: str) -> dict:
    descriptor = fetch_version(version_id, scope_id)
    status = descriptor.get("preview_status")
    if status not in {"ready"}:
        return {
            "kind": "pending",
            "ufs_version_id": version_id,
            "name": name,
            "status": status,
        }
    preview_kind = descriptor.get("preview_kind") or "binary"
    stream = f"/api/manager/files/{catalog_file_id}/download?inline=1"
    derivatives = fetch_derivatives(version_id, scope_id)
    items = derivatives.get("items") or []
    meta, ocr_text, has_office_pdf, has_thumbnail, page_thumbs = _preview_derivatives(items, stream)
    base = {"name": name, "source": "ufs", "ufs_version_id": version_id}
    if ocr_text:
        base["ocr_text"] = ocr_text[:20_000]
    if meta.get("ocr_blocks"):
        base["ocr_blocks"] = meta["ocr_blocks"]
    if meta.get("page_count"):
        base["page_count"] = meta.get("page_count")

    if preview_kind in {"office", "document", "presentation", "spreadsheet"} and has_office_pdf:
        return {**base, "kind": "pdf", "url": f"{stream}&derivative=office_pdf"}
    if preview_kind == "pdf":
        out = {**base, "kind": "pdf", "url": stream}
        if page_thumbs:
            out["page_thumbs"] = sorted(page_thumbs, key=lambda x: x["page"])[:12]
            if meta.get("large_pdf"):
                out["pdf_mode"] = "thumbs"
        return out
    if preview_kind == "spreadsheet" and meta.get("sheets"):
        sheets = meta.get("sheets") or []
        return {
            **base,
            "kind": "xlsx",
            "paged": True,
            "sheets": [
                {"sheet_id": str(i), "name": s.get("name") or f"Лист {i + 1}"}
                for i, s in enumerate(sheets[:32])
            ],
            "html": _spreadsheet_html(sheets) if len(sheets) <= 2 else None,
        }
    if preview_kind == "text" and (meta.get("preview") or meta.get("text")):
        body = meta.get("preview") or meta.get("text")
        from html import escape

        return {**base, "kind": "html", "html": f"<pre>{escape(body)}</pre>"}
    if preview_kind == "archive":
        return _archive_preview(base, meta)
    if preview_kind == "image":
        url = f"{stream}&derivative=thumbnail" if has_thumbnail else stream
        return {**base, "kind": "image", "url": url}
    if preview_kind == "media":
        mime = descriptor.get("detected_mime") or ""
        media_url = stream
        for item in items:
            if item.get("kind") == "media_preview" and item.get("state") == "ready":
                media_url = f"{stream}&derivative=media_preview"
                mime = "video/webm"
                break
        return {
            **base,
            "kind": "media",
            "media_type": "video" if mime.startswith("video/") else "audio",
            "url": media_url,
            "mime": mime,
            "transcoded": media_url != stream,
        }
    return {"kind": "download", "version_id": version_id, "name": name, "source": "ufs"}


def _spreadsheet_html(sheets: list) -> str:
    from html import escape

    parts = []
    for sheet in sheets[:5]:
        parts.append(f"<h3>{escape(sheet.get('name') or 'Sheet')}</h3><table>")
        for row in sheet.get("rows") or []:
            parts.append("<tr>")
            for cell in row:
                parts.append(f"<td>{escape(str(cell))}</td>")
            parts.append("</tr>")
        parts.append("</table>")
    return "".join(parts)

def _preview_derivatives(items, stream):
    meta: dict = {}
    ocr_text: str | None = None
    has_office_pdf = False
    has_thumbnail = False
    page_thumbs: list[dict] = []
    for item in items:
        kind = item.get("kind") or ""
        if kind.startswith("page_") and kind.endswith("_thumb") and item.get("state") == "ready":
            page_no = kind.replace("page_", "").replace("_thumb", "")
            page_thumbs.append(
                {
                    "page": int(page_no) if page_no.isdigit() else len(page_thumbs) + 1,
                    "url": f"{stream}&derivative={kind}",
                }
            )
        if item.get("kind") == "metadata" and item.get("state") == "ready":
            meta = item.get("metadata") or {}
        if item.get("kind") == "ocr" and item.get("state") == "ready":
            ocr_meta = item.get("metadata") or {}
            ocr_text = ocr_meta.get("text") or ocr_meta.get("ocr_text")
            if ocr_meta.get("blocks"):
                meta.setdefault("ocr_blocks", ocr_meta.get("blocks")[:200])
        if item.get("kind") == "office_pdf" and item.get("state") == "ready":
            has_office_pdf = True
        if item.get("kind") == "thumbnail" and item.get("state") == "ready":
            has_thumbnail = True

    return meta, ocr_text, has_office_pdf, has_thumbnail, page_thumbs


def _archive_preview(base, meta):
    raw_entries = meta.get("entries") or []
    mapped = [
        {
            "name": e.get("name") or e.get("id") or "?",
            "size": int(e.get("size") or 0),
            "compressed": int(e.get("size") or 0),
        }
        for e in raw_entries[:500]
    ]
    return {
        **base,
        "kind": "zip",
        "entries": mapped,
        "entry_count": len(raw_entries),
        "truncated": len(raw_entries) > 500,
        "note": "Дерево из UFS после проверки безопасности.",
    }
