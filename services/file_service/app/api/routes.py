from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Header, Request, Response
from starlette.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import domain
from app.auth import require_internal_auth, require_scope_id
from app.config import settings  # noqa: F401 — used in admin routes
from app.db import get_db
from app.errors import UfsError
from app.http_range import RangeHeaderError, parse_byte_range
from app.models import FileDerivative, FileJob, PolicyConfig, UploadSession
from app.storage import s3

public_router = APIRouter(prefix="/internal/v1")

router = APIRouter(prefix="/internal/v1", dependencies=[Depends(require_internal_auth)])


class UploadCreateIn(BaseModel):
    scope_id: str
    actor_id: str
    name: str
    size_bytes: int
    source: str = "api"
    idempotency_key: str | None = None
    target_file_id: str | None = None


class ManifestIn(BaseModel):
    scope_id: str
    business_ref: str
    items: list[dict] = Field(default_factory=list)


class DerivativeRequest(BaseModel):
    kind: str = "metadata"
    params: dict = Field(default_factory=dict)


class DiffIn(BaseModel):
    scope_id: str
    version_a: str
    version_b: str
    kind: str = "text"


@public_router.get("/health/live")
def health_live():
    return {"status": "live"}


@public_router.get("/metrics")
def prometheus_metrics(db: Session = Depends(get_db)):
    from starlette.responses import Response

    from app.metrics import render_metrics

    return Response(render_metrics(db), media_type="text/plain; version=0.0.4; charset=utf-8")


@public_router.get("/health/ready")
def health_ready(db: Session = Depends(get_db)):
    from sqlalchemy import text

    from app.processors.office import _soffice
    from app.security.scanner import ping_clamav

    db.execute(text("SELECT 1"))
    try:
        from app.storage.s3 import ensure_buckets

        ensure_buckets()
    except Exception as exc:
        raise UfsError("STORAGE_UNAVAILABLE", "Хранилище недоступно", status=503, retryable=True) from exc
    from app.config import settings

    av = ping_clamav()
    office = bool(_soffice())
    if settings.ready_requires_clamav and av != "ok":
        raise UfsError(
            "SCAN_UNAVAILABLE",
            "Проверка безопасности недоступна",
            status=503,
            retryable=True,
        )
    return {"status": "ready", "clamav": av, "libreoffice": office}


@router.post("/uploads", status_code=201)
def create_upload(body: UploadCreateIn, db: Session = Depends(get_db), idempotency_key: str | None = Header(default=None)):
    target_uuid = uuid.UUID(body.target_file_id) if body.target_file_id else None
    session = domain.create_upload(
        db,
        scope_id=body.scope_id,
        actor_id=body.actor_id,
        name=body.name,
        size_bytes=body.size_bytes,
        source=body.source,
        idempotency_key=idempotency_key or body.idempotency_key,
        fingerprint=None,
        target_file_id=target_uuid,
    )
    db.commit()
    return {
        "upload_id": str(session.id),
        "expiry": session.expires_at.isoformat(),
        "chunk_size": session.chunk_size,
        "method": session.upload_method,
        "version_id": str(session.completed_version_id) if session.completed_version_id else None,
    }


@router.put("/uploads/{upload_id}/parts/{part_no}")
async def upload_part(
    upload_id: str,
    part_no: int,
    request: Request,
    db: Session = Depends(get_db),
    scope_id: str = Depends(require_scope_id),
):
    session_row = db.get(UploadSession, uuid.UUID(upload_id))
    session_row = domain.assert_upload_session_scope(session_row, scope_id)
    expected = domain.expected_upload_part_bytes(session_row, part_no)
    buf = bytearray()
    async for chunk in request.stream():
        buf.extend(chunk)
        if len(buf) > expected:
            raise UfsError("CHECKSUM_MISMATCH", "Размер части превышает ожидаемый", status=422)
    raw = bytes(buf)
    session = domain.store_upload_part(db, uuid.UUID(upload_id), part_no, raw)
    db.commit()
    part = next((p for p in session.parts if p.part_no == part_no), None)
    return {"part": part_no, "etag": part.etag if part else "ok"}


@router.delete("/uploads/{upload_id}", status_code=204)
def delete_upload(upload_id: str, db: Session = Depends(get_db), scope_id: str = Depends(require_scope_id)):
    session_row = db.get(UploadSession, uuid.UUID(upload_id))
    domain.assert_upload_session_scope(session_row, scope_id)
    domain.abort_upload(db, uuid.UUID(upload_id))
    db.commit()
    return Response(status_code=204)


@router.get("/uploads/{upload_id}")
def get_upload(upload_id: str, db: Session = Depends(get_db), scope_id: str = Depends(require_scope_id)):
    session_row = db.get(UploadSession, uuid.UUID(upload_id))
    domain.assert_upload_session_scope(session_row, scope_id)
    return domain.get_upload_session(db, uuid.UUID(upload_id))


@router.post("/uploads/{upload_id}/complete", status_code=202)
def complete_upload(upload_id: str, db: Session = Depends(get_db), scope_id: str = Depends(require_scope_id)):
    session_row = db.get(UploadSession, uuid.UUID(upload_id))
    domain.assert_upload_session_scope(session_row, scope_id)
    version = domain.complete_upload(db, uuid.UUID(upload_id))
    db.commit()
    return {"version_id": str(version.id)}


@router.get("/files")
def list_files(scope_id: str, cursor: int = 0, limit: int = 50, db: Session = Depends(get_db)):
    return domain.list_files(db, scope_id, cursor=cursor, limit=limit)


@router.get("/files/{file_id}")
def get_file(file_id: str, db: Session = Depends(get_db), scope_id: str = Depends(require_scope_id)):
    domain.assert_file_scope(db, uuid.UUID(file_id), scope_id)
    return domain.get_file_row(db, uuid.UUID(file_id))


@router.get("/files/{file_id}/versions")
def get_file_versions(
    file_id: str,
    cursor: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    scope_id: str = Depends(require_scope_id),
):
    domain.assert_file_scope(db, uuid.UUID(file_id), scope_id)
    return domain.list_file_versions(db, uuid.UUID(file_id), cursor=cursor, limit=limit)


@router.get("/versions/{version_id}")
def get_version(version_id: str, db: Session = Depends(get_db), scope_id: str = Depends(require_scope_id)):
    vid = uuid.UUID(version_id)
    domain.assert_version_scope(db, vid, scope_id)
    return domain.version_descriptor(db, vid)


@router.get("/versions/{version_id}/original")
def download_original(
    version_id: str,
    request: Request,
    db: Session = Depends(get_db),
    scope_id: str = Depends(require_scope_id),
):
    vid = uuid.UUID(version_id)
    version = domain.assert_version_downloadable(db, vid, scope_id)
    blob = version.blob
    size = s3.object_size(blob.bucket, blob.storage_key)
    range_header = (request.headers.get("range") or "").strip()
    base_headers = {"Accept-Ranges": "bytes", "X-Content-Type-Options": "nosniff"}
    if not range_header:
        return StreamingResponse(
            s3.iter_chunks(blob.bucket, blob.storage_key),
            media_type=version.detected_mime,
            headers={**base_headers, "Content-Length": str(size)},
        )
    try:
        byte_range = parse_byte_range(range_header, size)
    except RangeHeaderError as exc:
        raise UfsError(
            "UNSUPPORTED_FORMAT",
            "Некорректный Range",
            status=416,
            headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes"},
        ) from exc
    if byte_range is None:
        raise UfsError(
            "RANGE_NOT_SATISFIABLE",
            "Диапазон байтов вне файла",
            status=416,
            headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes"},
        )
    return StreamingResponse(
        s3.iter_range_chunks(
            blob.bucket, blob.storage_key, byte_range.start, byte_range.end
        ),
        status_code=206,
        media_type=version.detected_mime,
        headers={
            **base_headers,
            "Content-Range": f"bytes {byte_range.start}-{byte_range.end}/{size}",
            "Content-Length": str(byte_range.length),
        },
    )


@router.get("/versions/{version_id}/sheets")
def version_sheets(version_id: str, db: Session = Depends(get_db), scope_id: str = Depends(require_scope_id)):
    vid = uuid.UUID(version_id)
    domain.assert_version_scope(db, vid, scope_id)
    return domain.sheet_index(db, vid)


@router.get("/versions/{version_id}/sheets/{sheet_id}/cells")
def version_sheet_cells(
    version_id: str,
    sheet_id: str,
    row: int = 0,
    col: int = 0,
    rows: int = 100,
    cols: int = 30,
    db: Session = Depends(get_db),
    scope_id: str = Depends(require_scope_id),
):
    vid = uuid.UUID(version_id)
    domain.assert_version_scope(db, vid, scope_id)
    return domain.sheet_cells(db, vid, sheet_id, row=row, col=col, rows=rows, cols=cols)


@router.get("/versions/{version_id}/archive/entries")
def version_archive_entries(
    version_id: str,
    parent_id: str = "",
    cursor: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    scope_id: str = Depends(require_scope_id),
):
    vid = uuid.UUID(version_id)
    domain.assert_version_scope(db, vid, scope_id)
    return domain.archive_entries(db, vid, parent_id=parent_id, cursor=cursor, limit=limit)


@router.post("/versions/{version_id}/trash")
def trash_version(
    version_id: str,
    expected_row_version: int | None = None,
    db: Session = Depends(get_db),
    scope_id: str = Depends(require_scope_id),
):
    vid = uuid.UUID(version_id)
    domain.assert_version_scope(db, vid, scope_id)
    result = domain.set_lifecycle(db, vid, target="trash", expected_row_version=expected_row_version)
    db.commit()
    return result


class RetentionIn(BaseModel):
    legal_hold: bool | None = None
    retention_until: str | None = None


@router.post("/versions/{version_id}/retention")
def set_retention(
    version_id: str,
    body: RetentionIn,
    db: Session = Depends(get_db),
    scope_id: str = Depends(require_scope_id),
):
    from datetime import datetime

    vid = uuid.UUID(version_id)
    domain.assert_version_scope(db, vid, scope_id)
    until = None
    if body.retention_until:
        until = datetime.fromisoformat(body.retention_until.replace("Z", "+00:00"))
    result = domain.set_retention_policy(
        db, vid, legal_hold=body.legal_hold, retention_until=until
    )
    db.commit()
    return result


@router.post("/versions/{version_id}/restore")
def restore_version(
    version_id: str,
    expected_row_version: int | None = None,
    db: Session = Depends(get_db),
    scope_id: str = Depends(require_scope_id),
):
    vid = uuid.UUID(version_id)
    domain.assert_version_scope(db, vid, scope_id)
    result = domain.set_lifecycle(db, vid, target="active", expected_row_version=expected_row_version)
    db.commit()
    return result


@router.post("/versions/{version_id}/derivatives", status_code=202)
def request_derivative(
    version_id: str,
    body: DerivativeRequest,
    db: Session = Depends(get_db),
    scope_id: str = Depends(require_scope_id),
):
    vid = uuid.UUID(version_id)
    domain.assert_version_scope(db, vid, scope_id)
    job_kind = "ocr" if body.kind == "ocr" else "watermark" if body.kind == "watermark" else "preview"
    job = domain.enqueue_job(
        db,
        kind=job_kind,
        dedup_key=f"{job_kind}:{version_id}:{body.kind}",
        payload={"version_id": version_id, "kind": body.kind, "params": body.params},
        priority=70,
    )
    db.commit()
    return {"job_id": str(job.id), "status": "queued"}


@router.get("/versions/{version_id}/derivatives")
def list_derivatives(version_id: str, db: Session = Depends(get_db), scope_id: str = Depends(require_scope_id)):
    vid = uuid.UUID(version_id)
    domain.assert_version_scope(db, vid, scope_id)
    rows = db.query(FileDerivative).filter(FileDerivative.version_id == vid).all()
    return {
        "items": [
            {"id": str(row.id), "kind": row.kind, "state": row.status, "metadata": row.metadata_json or {}}
            for row in rows
        ]
    }


@router.get("/derivatives/{derivative_id}/content")
def derivative_content(derivative_id: str, db: Session = Depends(get_db), scope_id: str = Depends(require_scope_id)):
    row = db.get(FileDerivative, uuid.UUID(derivative_id))
    if row:
        domain.assert_version_scope(db, row.version_id, scope_id)
    if not row or not row.object_key:
        meta = row.metadata_json if row else {}
        return {"metadata": meta}
    raw = s3.get_bytes(settings.s3_bucket_derivatives, row.object_key)
    return Response(raw, media_type=row.content_type or "application/octet-stream")


class LinkIn(BaseModel):
    scope_id: str
    actor_id: str
    permissions: dict = Field(default_factory=lambda: {"upload": True, "download": False})
    expires_in_hours: int = 72


@router.post("/links", status_code=201)
def create_link(body: LinkIn, db: Session = Depends(get_db)):
    from datetime import datetime, timedelta, timezone

    expires = datetime.now(timezone.utc) + timedelta(hours=min(body.expires_in_hours, 24 * 30))
    link, token = domain.create_link(
        db,
        scope_id=body.scope_id,
        permissions=body.permissions,
        expires_at=expires,
        actor_id=body.actor_id,
    )
    db.commit()
    return {"link_id": str(link.id), "token": token, "expires_at": expires.isoformat()}


@router.delete("/links/{link_id}", status_code=204)
def delete_link(link_id: str, actor_id: str = "system", db: Session = Depends(get_db)):
    domain.revoke_link(db, uuid.UUID(link_id), actor_id=actor_id)
    db.commit()
    return Response(status_code=204)


@router.post("/manifests", status_code=201)
def create_manifest(body: ManifestIn, db: Session = Depends(get_db)):
    manifest = domain.create_manifest(db, scope_id=body.scope_id, business_ref=body.business_ref, items=body.items)
    db.commit()
    return {"manifest_id": str(manifest.id), "manifest_hash": manifest.manifest_hash}


@router.get("/manifests/{manifest_id}")
def get_manifest(manifest_id: str, db: Session = Depends(get_db), scope_id: str = Depends(require_scope_id)):
    manifest = domain.assert_manifest_scope(db, uuid.UUID(manifest_id), scope_id)
    return {"id": str(manifest.id), "items": manifest.items_json, "hash": manifest.manifest_hash}


@router.post("/manifests/{manifest_id}/zip", status_code=202)
def manifest_zip(manifest_id: str, db: Session = Depends(get_db), scope_id: str = Depends(require_scope_id)):
    domain.assert_manifest_scope(db, uuid.UUID(manifest_id), scope_id)
    job = domain.enqueue_job(
        db,
        kind="manifest_zip",
        dedup_key=f"manifest_zip:{manifest_id}",
        payload={"manifest_id": manifest_id, "scope_id": scope_id},
        priority=60,
    )
    db.commit()
    return {"job_id": str(job.id)}


@router.get("/events")
def list_events(scope_id: str, cursor: int = 0, limit: int = 50, db: Session = Depends(get_db)):
    from app import events as outbox

    return outbox.list_events(db, scope_id, cursor=cursor, limit=limit)


@router.post("/diff", status_code=202)
def create_diff(body: DiffIn, db: Session = Depends(get_db)):
    domain.assert_version_scope(db, uuid.UUID(body.version_a), body.scope_id)
    domain.assert_version_scope(db, uuid.UUID(body.version_b), body.scope_id)
    job = domain.enqueue_job(db, kind="diff", dedup_key=f"diff:{body.version_a}:{body.version_b}:{body.kind}", payload=body.model_dump())
    db.commit()
    return {"job_id": str(job.id)}


@router.get("/search")
def search(scope_id: str, query: str, mode: str = "metadata", cursor: int = 0, limit: int = 50, db: Session = Depends(get_db)):
    if mode == "semantic":
        from app.semantic import semantic_search

        return {
            "items": semantic_search(db, scope_id, query, limit=limit),
            "mode": "token_overlap",
            "note": "keyword overlap surrogate, not embedding semantic search",
        }
    return domain.search_scope(db, scope_id, query, mode=mode, cursor=cursor, limit=limit)


class CompletenessIn(BaseModel):
    items: list[dict] = Field(default_factory=list)
    requirements: list[dict] = Field(default_factory=list)


@router.post("/completeness")
def completeness(body: CompletenessIn):
    return domain.check_completeness(body.items, body.requirements)


@router.post("/versions/{version_id}/archive/entries/{entry_id}/extract", status_code=202)
def extract_archive_entry(version_id: str, entry_id: str, db: Session = Depends(get_db)):
    job = domain.enqueue_job(
        db,
        kind="archive_extract",
        dedup_key=f"extract:{version_id}:{entry_id}",
        payload={"version_id": version_id, "entry_id": entry_id},
        priority=75,
    )
    db.commit()
    return {"job_id": str(job.id)}


@router.get("/jobs/{job_id}")
def get_job(job_id: str, db: Session = Depends(get_db)):
    job = db.get(FileJob, uuid.UUID(job_id))
    if not job:
        raise UfsError("FILE_NOT_FOUND", "Задание не найдено", status=404)
    return {
        "id": str(job.id),
        "state": job.state,
        "kind": job.kind,
        "attempts": job.attempts,
        "last_error": job.last_error,
        "progress": 1.0 if job.state == "completed" else 0.0 if job.state == "queued" else None,
    }


@router.get("/admin/health")
def admin_health(db: Session = Depends(get_db)):
    return domain.admin_metrics(db)


@router.get("/admin/jobs")
def admin_jobs(db: Session = Depends(get_db), limit: int = 50):
    rows = db.query(FileJob).order_by(FileJob.next_run_at.desc()).limit(min(limit, 100)).all()
    return {
        "items": [
            {"id": str(row.id), "kind": row.kind, "state": row.state, "attempts": row.attempts, "last_error": row.last_error}
            for row in rows
        ]
    }


@router.get("/admin/policies")
def admin_policies(db: Session = Depends(get_db)):
    row = db.get(PolicyConfig, 1)
    if not row:
        row = PolicyConfig(id=1, body_json={"max_file_bytes": settings.file_max_bytes, "scope_quota_bytes": settings.scope_quota_bytes})
        db.add(row)
        db.commit()
    return {"version": row.version, "body": row.body_json}


@router.put("/admin/policies")
def admin_put_policies(body: dict, db: Session = Depends(get_db)):
    row = db.get(PolicyConfig, 1)
    if not row:
        row = PolicyConfig(id=1)
    row.body_json = body
    row.version += 1
    db.add(row)
    db.commit()
    return {"version": row.version, "body": row.body_json}


@router.get("/admin/audit")
def admin_audit(scope_id: str | None = None, cursor: int = 0, limit: int = 50, db: Session = Depends(get_db)):
    from app.models import FileAudit

    q = db.query(FileAudit).order_by(FileAudit.created_at.desc())
    if scope_id:
        q = q.filter(FileAudit.scope_id == scope_id)
    rows = q.offset(cursor).limit(min(limit, 100)).all()
    return {
        "items": [
            {
                "id": str(row.id),
                "actor": row.actor,
                "action": row.action,
                "scope_id": row.scope_id,
                "entity_id": row.entity_id,
                "outcome": row.outcome,
                "at": row.created_at.isoformat(),
            }
            for row in rows
        ]
    }


class MaintenanceIn(BaseModel):
    kind: str
    scope: str = ""
    dry_run: bool = True


@router.post("/admin/maintenance", status_code=202)
def admin_maintenance(body: MaintenanceIn, db: Session = Depends(get_db)):
    job = domain.enqueue_job(
        db,
        kind="maintenance",
        dedup_key=f"maintenance:{body.kind}:{body.scope}:{body.dry_run}",
        payload=body.model_dump(),
        priority=50,
    )
    db.commit()
    return {"job_id": str(job.id)}


@router.post("/admin/jobs/{job_id}/cancel")
def admin_cancel(job_id: str, db: Session = Depends(get_db)):
    job = db.get(FileJob, uuid.UUID(job_id))
    if not job:
        raise UfsError("FILE_NOT_FOUND", "Задание не найдено", status=404)
    if job.state == "processing":
        job.payload_json = {**job.payload_json, "cancel_requested": True}
        db.add(job)
        db.commit()
        return {"id": str(job.id), "state": "cancelling"}
    job.state = "cancelled"
    db.add(job)
    db.commit()
    return {"id": str(job.id), "state": job.state}


@router.post("/admin/jobs/{job_id}/priority")
def admin_priority(job_id: str, priority: int = 50, db: Session = Depends(get_db)):
    job = db.get(FileJob, uuid.UUID(job_id))
    if not job:
        raise UfsError("FILE_NOT_FOUND", "Задание не найдено", status=404)
    job.priority = max(1, min(priority, 200))
    db.add(job)
    db.commit()
    return {"id": str(job.id), "priority": job.priority}


@router.post("/admin/jobs/{job_id}/retry", status_code=202)
def admin_retry(job_id: str, db: Session = Depends(get_db)):
    job = db.get(FileJob, uuid.UUID(job_id))
    if not job:
        raise UfsError("FILE_NOT_FOUND", "Задание не найдено", status=404)
    job.state = "queued"
    job.attempts = 0
    job.last_error = None
    db.add(job)
    db.commit()
    return {"id": str(job.id), "state": job.state}
