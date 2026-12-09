"""Internal HTTP client for Universal File Service (UFS)."""

from __future__ import annotations

import httpx

from bot.config import settings


class FileServiceError(RuntimeError):
    def __init__(self, code: str, message: str, *, status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def _headers(*, scope_id: str | None = None, idempotency_key: str | None = None) -> dict[str, str]:
    headers = {"X-File-Service-Token": settings.ufs_internal_auth_key}
    if scope_id:
        headers["X-Scope-Id"] = scope_id
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    return headers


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
    base = settings.ufs_base_url.rstrip("/")
    body = {
        "scope_id": scope_id,
        "actor_id": str(actor_id),
        "name": name,
        "size_bytes": len(raw),
        "source": source,
    }
    if target_file_id:
        body["target_file_id"] = target_file_id
    with httpx.Client(timeout=120.0) as client:
        create = client.post(
            f"{base}/internal/v1/uploads",
            json=body,
            headers=_headers(scope_id=scope_id, idempotency_key=idempotency_key),
        )
        if create.status_code >= 400:
            raise FileServiceError("UPLOAD_FAILED", create.text, status=create.status_code)
        payload = create.json()
        upload_id = payload["upload_id"]
        chunk = int(payload.get("chunk_size") or len(raw))
        method = payload.get("method") or "single-part"
        if method == "multipart" and chunk > 0:
            part_no = 0
            offset = 0
            while offset < len(raw):
                piece = raw[offset : offset + chunk]
                put = client.put(
                    f"{base}/internal/v1/uploads/{upload_id}/parts/{part_no}",
                    content=piece,
                    headers=_headers(scope_id=scope_id),
                )
                if put.status_code >= 400:
                    raise FileServiceError("UPLOAD_FAILED", put.text, status=put.status_code)
                offset += len(piece)
                part_no += 1
        else:
            put = client.put(
                f"{base}/internal/v1/uploads/{upload_id}/parts/0",
                content=raw,
                headers=_headers(scope_id=scope_id),
            )
            if put.status_code >= 400:
                raise FileServiceError("UPLOAD_FAILED", put.text, status=put.status_code)
        done = client.post(
            f"{base}/internal/v1/uploads/{upload_id}/complete",
            headers=_headers(scope_id=scope_id),
        )
        if done.status_code >= 400:
            raise FileServiceError("UPLOAD_FAILED", done.text, status=done.status_code)
        return done.json()["version_id"]


def fetch_version(version_id: str, scope_id: str) -> dict:
    base = settings.ufs_base_url.rstrip("/")
    with httpx.Client(timeout=60.0) as client:
        response = client.get(
            f"{base}/internal/v1/versions/{version_id}",
            headers=_headers(scope_id=scope_id),
        )
        if response.status_code >= 400:
            raise FileServiceError("FILE_NOT_FOUND", response.text, status=response.status_code)
        return response.json()


def fetch_derivatives(version_id: str, scope_id: str) -> dict:
    base = settings.ufs_base_url.rstrip("/")
    with httpx.Client(timeout=60.0) as client:
        response = client.get(
            f"{base}/internal/v1/versions/{version_id}/derivatives",
            headers=_headers(scope_id=scope_id),
        )
        if response.status_code >= 400:
            raise FileServiceError("FILE_NOT_FOUND", response.text, status=response.status_code)
        return response.json()


def fetch_original(version_id: str, scope_id: str) -> tuple[bytes, str]:
    base = settings.ufs_base_url.rstrip("/")
    with httpx.Client(timeout=120.0) as client:
        response = client.get(
            f"{base}/internal/v1/versions/{version_id}/original",
            headers=_headers(scope_id=scope_id),
        )
        if response.status_code >= 400:
            raise FileServiceError("FILE_NOT_FOUND", response.text, status=response.status_code)
        mime = response.headers.get("content-type") or "application/octet-stream"
        return response.content, mime


def fetch_derivative_bytes(version_id: str, scope_id: str, kind: str) -> tuple[bytes, str]:
    derivatives = fetch_derivatives(version_id, scope_id)
    target_id = None
    for item in derivatives.get("items") or []:
        if item.get("kind") == kind and item.get("state") == "ready":
            target_id = item.get("id")
            break
    if not target_id:
        raise FileServiceError("DERIVATIVE_NOT_READY", f"Производный объект {kind} не готов")
    base = settings.ufs_base_url.rstrip("/")
    with httpx.Client(timeout=120.0) as client:
        response = client.get(
            f"{base}/internal/v1/derivatives/{target_id}/content",
            headers=_headers(scope_id=scope_id),
        )
        if response.status_code >= 400:
            raise FileServiceError("FILE_NOT_FOUND", response.text, status=response.status_code)
        mime = response.headers.get("content-type") or "application/octet-stream"
        return response.content, mime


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
    if preview_kind in {"office", "document", "presentation", "spreadsheet"}:
        derivatives = fetch_derivatives(version_id, scope_id)
        has_office_pdf = any(
            d.get("kind") == "office_pdf" and d.get("state") == "ready" for d in derivatives.get("items") or []
        )
        if has_office_pdf:
            return {
                "kind": "pdf",
                "url": f"{stream}&derivative=office_pdf",
                "name": name,
                "source": "ufs",
            }
    if preview_kind == "pdf":
        return {"kind": "pdf", "url": stream, "name": name, "source": "ufs"}
    meta = {}
    for item in fetch_derivatives(version_id, scope_id).get("items") or []:
        if item.get("kind") == "metadata" and item.get("state") == "ready":
            meta = item.get("metadata") or {}
            break
    if preview_kind == "spreadsheet" and meta.get("sheets"):
        return {"kind": "html", "html": _spreadsheet_html(meta["sheets"]), "name": name, "source": "ufs"}
    if preview_kind == "text" and (meta.get("preview") or meta.get("text")):
        body = meta.get("preview") or meta.get("text")
        from html import escape

        return {"kind": "html", "html": f"<pre>{escape(body)}</pre>", "name": name, "source": "ufs"}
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