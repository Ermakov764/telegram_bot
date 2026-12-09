from __future__ import annotations

import hashlib
import io
import secrets
import tempfile
import uuid
import zipfile
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import events
from app.config import settings
from app.errors import UfsError
from app.models import (
    FileAudit,
    FileBlob,
    FileDerivative,
    FileJob,
    FileLink,
    FileManifest,
    FileRow,
    FileSearchDoc,
    FileVersion,
    UploadPart,
    UploadSession,
)
from app.processors.registry import preview_kind_for_mime, process_preview
from app.processors.types import PROCESSOR_VERSION
from app.security.limits import assert_upload_size, commit_scope_quota, release_scope_quota, reserve_scope_quota, upload_not_expired
from app.security.mime import detect_mime, is_blocked_mime
from app.security.scanner import scan_bytes, scan_stream
from app.storage import s3


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def audit(db: Session, *, actor: str, action: str, scope_id: str, entity_id: str, outcome: str, details: dict | None = None) -> None:
    db.add(
        FileAudit(
            actor=actor,
            action=action,
            scope_id=scope_id,
            entity_id=entity_id,
            outcome=outcome,
            details_json=details,
        )
    )


def create_upload(
    db: Session,
    *,
    scope_id: str,
    actor_id: str,
    name: str,
    size_bytes: int,
    source: str,
    idempotency_key: str | None,
    fingerprint: str | None,
    target_file_id: uuid.UUID | None = None,
) -> UploadSession:
    assert_upload_size(size_bytes)
    if idempotency_key:
        existing = db.scalars(
            select(UploadSession).where(
                UploadSession.scope_id == scope_id,
                UploadSession.idempotency_key == idempotency_key,
            )
        ).first()
        if existing:
            if fingerprint and existing.fingerprint != fingerprint:
                raise UfsError("VERSION_CONFLICT", "Идентификатор уже использован для другого файла", status=409)
            if existing.expected_bytes != size_bytes or existing.display_name != name:
                raise UfsError("VERSION_CONFLICT", "Идентификатор уже использован для другого файла", status=409)
            return existing
    reserve_scope_quota(db, scope_id, size_bytes)
    chunk = min(settings.chunk_size_bytes, size_bytes)
    method = "multipart" if size_bytes > chunk else "single-part"
    session = UploadSession(
        scope_id=scope_id,
        actor_id=actor_id,
        display_name=name[:512],
        expected_bytes=size_bytes,
        idempotency_key=idempotency_key,
        fingerprint=fingerprint,
        expires_at=_utcnow() + timedelta(hours=settings.upload_expiry_hours),
        storage_key=f"quarantine/{scope_id}/{uuid.uuid4().hex}",
        state="uploading",
        upload_method=method,
        chunk_size=chunk,
        target_file_id=target_file_id,
    )
    db.add(session)
    db.flush()
    audit(db, actor=actor_id, action="upload.create", scope_id=scope_id, entity_id=str(session.id), outcome="ok", details={"source": source})
    return session


def _part_count(session: UploadSession) -> int:
    if session.upload_method == "single-part":
        return 1
    return (session.expected_bytes + session.chunk_size - 1) // session.chunk_size


def assert_upload_session_scope(session: UploadSession | None, scope_id: str) -> UploadSession:
    if not session:
        raise UfsError("FILE_NOT_FOUND", "Сессия загрузки не найдена", status=404)
    if session.scope_id != scope_id:
        raise UfsError("ACCESS_REVOKED", "Область доступа не совпадает с сессией загрузки", status=403)
    return session


def expected_upload_part_bytes(session: UploadSession, part_no: int) -> int:
    max_part = _part_count(session) - 1
    if part_no < 0 or part_no > max_part:
        raise UfsError("UNSUPPORTED_FORMAT", "Некорректный номер части", status=416)
    if session.upload_method == "single-part":
        return int(session.expected_bytes)
    if part_no == max_part:
        return int(session.expected_bytes - session.chunk_size * part_no)
    return int(session.chunk_size)


def store_upload_part(db: Session, session_id: uuid.UUID, part_no: int, raw: bytes) -> UploadSession:
    session = db.get(UploadSession, session_id)
    if not session:
        raise UfsError("FILE_NOT_FOUND", "Сессия загрузки не найдена", status=404)
    upload_not_expired(session.expires_at)
    if session.state not in {"uploading", "quarantine"}:
        raise UfsError("VERSION_CONFLICT", "Сессия загрузки уже завершена", status=409)
    expected_part_size = expected_upload_part_bytes(session, part_no)
    if len(raw) != expected_part_size:
        raise UfsError("CHECKSUM_MISMATCH", "Размер части не совпадает", status=422)
    etag = hashlib.sha256(raw).hexdigest()
    existing = db.scalars(
        select(UploadPart).where(UploadPart.session_id == session.id, UploadPart.part_no == part_no)
    ).first()
    if existing:
        if existing.etag != etag:
            raise UfsError("VERSION_CONFLICT", "Часть уже загружена с другим содержимым", status=409)
        return session
    key = f"{session.storage_key}/part-{part_no}"
    s3.put_bytes(settings.s3_bucket_quarantine, key, raw)
    db.add(UploadPart(session_id=session.id, part_no=part_no, size_bytes=len(raw), etag=etag, storage_key=key))
    session.state = "quarantine"
    db.flush()
    session.received_bytes = sum(
        p.size_bytes for p in db.scalars(select(UploadPart).where(UploadPart.session_id == session.id)).all()
    )
    db.add(session)
    db.flush()
    return session


def sweep_expired_upload_sessions(db: Session, *, limit: int = 32) -> int:
    """Release quota and remove stale upload sessions (UFS-02)."""
    now = _utcnow()
    sessions = db.scalars(
        select(UploadSession)
        .where(
            UploadSession.state.in_({"uploading", "quarantine"}),
            UploadSession.expires_at < now,
        )
        .with_for_update(skip_locked=True)
        .limit(limit)
    ).all()
    for session in sessions:
        for part in list(session.parts):
            try:
                s3.delete_object(settings.s3_bucket_quarantine, part.storage_key)
            except Exception:
                pass
        try:
            s3.delete_object(settings.s3_bucket_quarantine, session.storage_key)
        except Exception:
            pass
        release_scope_quota(db, session.scope_id, session.expected_bytes)
        session.state = "expired"
        db.add(session)
        audit(
            db,
            actor="system",
            action="upload.expire",
            scope_id=session.scope_id,
            entity_id=str(session.id),
            outcome="ok",
        )
    return len(sessions)


def abort_upload(db: Session, session_id: uuid.UUID) -> None:
    session = db.get(UploadSession, session_id)
    if not session:
        raise UfsError("FILE_NOT_FOUND", "Сессия загрузки не найдена", status=404)
    if session.state == "completed":
        raise UfsError("VERSION_CONFLICT", "Загрузка уже завершена", status=409)
    for part in list(session.parts):
        s3.delete_object(settings.s3_bucket_quarantine, part.storage_key)
    if session.upload_method == "single-part":
        s3.delete_object(settings.s3_bucket_quarantine, session.storage_key)
    release_scope_quota(db, session.scope_id, session.expected_bytes)
    session.state = "aborted"
    db.add(session)
    audit(db, actor=session.actor_id, action="upload.abort", scope_id=session.scope_id, entity_id=str(session.id), outcome="ok")


def stream_sha256_upload(db: Session, session: UploadSession) -> tuple[bytes, str]:
    """Legacy helper; complete_upload uses _materialize_quarantine_object (streaming)."""
    hexdigest = _materialize_quarantine_object(db, session)
    if session.upload_method == "single-part" and session.expected_bytes <= settings.max_scan_inline_bytes:
        raw = s3.get_bytes(settings.s3_bucket_quarantine, session.storage_key)
        return raw, hexdigest
    return b"", hexdigest


def _cleanup_upload_parts(db: Session, session: UploadSession) -> None:
    for part in list(session.parts):
        try:
            s3.delete_object(settings.s3_bucket_quarantine, part.storage_key)
        except Exception:
            pass
        db.delete(part)


def _materialize_quarantine_object(db: Session, session: UploadSession) -> str:
    """Assemble parts into session.storage_key (UFS-01). Returns SHA-256 hex of assembled object."""
    parts = sorted(session.parts, key=lambda p: p.part_no)
    bucket = settings.s3_bucket_quarantine
    if session.upload_method == "single-part":
        if len(parts) != 1:
            raise UfsError("CHECKSUM_MISMATCH", "Ожидается одна часть", status=409)
        part_key = parts[0].storage_key
        if part_key != session.storage_key:
            digest, size = s3.sha256_object(bucket, part_key)
            if size != session.expected_bytes:
                raise UfsError("CHECKSUM_MISMATCH", "Итоговый размер не совпадает", status=422)
            with tempfile.SpooledTemporaryFile(max_size=settings.upload_spool_bytes) as tmp:
                for piece in s3.iter_chunks(bucket, part_key):
                    tmp.write(piece)
                tmp.seek(0)
                s3.put_stream(bucket, session.storage_key, tmp, size)
        else:
            digest, size = s3.sha256_object(bucket, session.storage_key)
            if size != session.expected_bytes:
                raise UfsError("CHECKSUM_MISMATCH", "Итоговый размер не совпадает", status=422)
        return digest
    expected = _part_count(session)
    if len(parts) != expected:
        raise UfsError("CHECKSUM_MISMATCH", "Не все части загружены", status=409)
    part_keys = [p.storage_key for p in parts]
    try:
        digest, _size = s3.assemble_parts_to_key(
            src_bucket=bucket,
            part_keys=part_keys,
            dst_bucket=bucket,
            dst_key=session.storage_key,
            expected_size=session.expected_bytes,
            spool_max=settings.upload_spool_bytes,
        )
    except ValueError as exc:
        raise UfsError("CHECKSUM_MISMATCH", str(exc), status=422) from exc
    _cleanup_upload_parts(db, session)
    db.flush()
    db.expire(session, ["parts"])
    return digest


def _assemble_upload_bytes(db: Session, session: UploadSession) -> bytes:
    if session.upload_method == "single-part":
        part = db.scalars(select(UploadPart).where(UploadPart.session_id == session.id, UploadPart.part_no == 0)).first()
        if part:
            return s3.get_bytes(settings.s3_bucket_quarantine, part.storage_key)
        return s3.get_bytes(settings.s3_bucket_quarantine, session.storage_key)
    parts = sorted(session.parts, key=lambda p: p.part_no)
    expected = _part_count(session)
    if len(parts) != expected:
        raise UfsError("CHECKSUM_MISMATCH", "Не все части загружены", status=409)
    buf = io.BytesIO()
    for part in parts:
        buf.write(s3.get_bytes(settings.s3_bucket_quarantine, part.storage_key))
    raw = buf.getvalue()
    if len(raw) != session.expected_bytes:
        raise UfsError("CHECKSUM_MISMATCH", "Итоговый размер не совпадает", status=422)
    return raw


def complete_upload(db: Session, session_id: uuid.UUID, *, actor_id: str | None = None) -> FileVersion:
    session = db.scalars(
        select(UploadSession).where(UploadSession.id == session_id).with_for_update()
    ).first()
    if not session:
        raise UfsError("FILE_NOT_FOUND", "Сессия загрузки не найдена", status=404)
    actor_id = actor_id or session.actor_id
    if session.completed_version_id:
        existing = db.get(FileVersion, session.completed_version_id)
        if existing:
            return existing
    upload_not_expired(session.expires_at)
    if session.received_bytes != session.expected_bytes:
        raise UfsError("CHECKSUM_MISMATCH", "Загрузка не завершена", status=409)
    digest = _materialize_quarantine_object(db, session)
    db.refresh(session)
    if session.completed_version_id:
        existing = db.get(FileVersion, session.completed_version_id)
        if existing:
            return existing
    q_bucket = settings.s3_bucket_quarantine
    q_key = session.storage_key
    size_bytes = session.expected_bytes
    if size_bytes <= settings.max_scan_inline_bytes:
        inspect = s3.get_bytes(q_bucket, q_key)
    else:
        inspect = s3.read_prefix(q_bucket, q_key, 65536)
    mime = detect_mime(session.display_name, inspect)
    from app.security.password import is_encrypted_office, is_password_protected_zip

    if is_password_protected_zip(inspect) or is_encrypted_office(inspect):
        session.state = "blocked"
        db.add(session)
        release_scope_quota(db, session.scope_id, session.expected_bytes)
        raise UfsError("PASSWORD_PROTECTED", "Документ защищён паролем", status=415)
    if is_blocked_mime(mime, name=session.display_name):
        session.state = "blocked"
        db.add(session)
        release_scope_quota(db, session.scope_id, session.expected_bytes)
        raise UfsError("UNSUPPORTED_FORMAT", "Тип файла запрещён политикой", status=415)
    scan_status, engine = scan_stream(s3.iter_chunks(q_bucket, q_key))
    if scan_status == "blocked":
        session.state = "blocked"
        db.add(session)
        release_scope_quota(db, session.scope_id, session.expected_bytes)
        raise UfsError("SCAN_BLOCKED", "Файл заблокирован проверкой безопасности", status=403)
    if scan_status == "scan_unavailable":
        session.state = "scan_error"
        db.add(session)
        db.flush()
        raise UfsError("SCAN_UNAVAILABLE", "Проверка безопасности недоступна", status=503, retryable=True)
    blob = db.scalars(
        select(FileBlob).where(
            FileBlob.scope_id == session.scope_id,
            FileBlob.sha256 == digest,
            FileBlob.size_bytes == size_bytes,
            FileBlob.scan_status == "clean",
        )
    ).first()
    dst_key = f"originals/{session.scope_id}/{digest}"
    if not blob:
        s3.move_object(settings.s3_bucket_quarantine, session.storage_key, settings.s3_bucket_originals, dst_key)
        blob = FileBlob(
            scope_id=session.scope_id,
            sha256=digest,
            size_bytes=size_bytes,
            storage_key=dst_key,
            bucket=settings.s3_bucket_originals,
            scan_status="clean",
            scan_engine_version=engine,
            scanned_at=_utcnow(),
        )
        db.add(blob)
        db.flush()
    else:
        s3.delete_object(settings.s3_bucket_quarantine, session.storage_key)
    if session.target_file_id:
        file_row = db.scalars(
            select(FileRow).where(FileRow.id == session.target_file_id).with_for_update()
        ).first()
        if not file_row or file_row.scope_id != session.scope_id:
            raise UfsError("FILE_NOT_FOUND", "Целевой файл не найден", status=404)
        max_no = db.scalar(
            select(func.max(FileVersion.version_no)).where(FileVersion.file_id == file_row.id)
        ) or 0
        version_no = int(max_no) + 1
    else:
        file_row = FileRow(scope_id=session.scope_id, created_by=actor_id, display_name=session.display_name)
        db.add(file_row)
        db.flush()
        version_no = 1
    version = FileVersion(
        file_id=file_row.id,
        version_no=version_no,
        blob_id=blob.id,
        original_name=session.display_name,
        detected_mime=mime,
        uploader=actor_id,
        preview_kind=preview_kind_for_mime(mime, session.display_name),
        preview_status="queued",
    )
    db.add(version)
    db.flush()
    file_row.current_version_id = version.id
    file_row.display_name = session.display_name
    db.add(file_row)
    session.state = "completed"
    session.completed_version_id = version.id
    db.add(session)
    commit_scope_quota(db, session.scope_id, session.expected_bytes)
    enqueue_job(
        db,
        kind="preview",
        dedup_key=f"preview:{version.id}:{PROCESSOR_VERSION}",
        payload={"version_id": str(version.id)},
        priority=80,
    )
    audit(db, actor=actor_id, action="upload.complete", scope_id=session.scope_id, entity_id=str(version.id), outcome="ok")
    events.emit(
        db,
        event_type="file.upload.completed",
        scope_id=session.scope_id,
        aggregate_id=str(version.id),
        data={"version_id": str(version.id), "file_id": str(file_row.id)},
    )
    return version


def enqueue_job(db: Session, *, kind: str, dedup_key: str, payload: dict, priority: int = 100) -> FileJob:
    existing = db.scalars(select(FileJob).where(FileJob.dedup_key == dedup_key)).first()
    if existing:
        return existing
    job = FileJob(dedup_key=dedup_key, kind=kind, payload_json=payload, priority=priority)
    db.add(job)
    db.flush()
    return job


def version_descriptor(db: Session, version_id: uuid.UUID) -> dict:
    version = db.get(FileVersion, version_id)
    if not version:
        raise UfsError("FILE_NOT_FOUND", "Версия не найдена", status=404)
    file_row = db.get(FileRow, version.file_id)
    blob = db.get(FileBlob, version.blob_id)
    derivatives = db.scalars(select(FileDerivative).where(FileDerivative.version_id == version.id)).all()
    security = "clean" if blob and blob.scan_status == "clean" else blob.scan_status if blob else "unknown"
    return {
        "file_id": str(file_row.id),
        "version_id": str(version.id),
        "version_no": version.version_no,
        "name": version.original_name,
        "size_bytes": blob.size_bytes if blob else 0,
        "detected_mime": version.detected_mime,
        "security_status": security,
        "preview_status": version.preview_status,
        "lifecycle": file_row.lifecycle,
        "preview_kind": version.preview_kind,
        "capabilities": {
            "preview": version.preview_status in {"ready", "queued", "processing"},
            "download": security == "clean",
            "sheet_navigation": version.preview_kind == "spreadsheet",
            "search": version.preview_kind in {"pdf", "text", "spreadsheet"},
            "compare_versions": True,
        },
        "derivatives": [{"id": str(d.id), "kind": d.kind, "state": d.status} for d in derivatives],
    }


def _job_publish_gate(db: Session, job: FileJob, publish_token: int) -> bool:
    current = db.get(FileJob, job.id)
    return bool(current and current.state == "processing" and current.fencing_token == publish_token)


def _discard_staged_objects(bucket: str, keys: list[str]) -> None:
    for key in keys:
        try:
            s3.delete_object(bucket, key)
        except Exception:
            pass


def _abort_superseded_publish(db: Session, job: FileJob, bucket: str, staging_keys: list[str]) -> None:
    _discard_staged_objects(bucket, staging_keys)
    job.state = "queued"
    job.last_error = "publish_superseded"
    job.lease_owner = None
    job.lease_until = None
    db.add(job)


def _preview_failure(meta: dict, artifacts: list) -> str | None:
    status = str((meta or {}).get("status") or "")
    if status in {"conversion_failed", "timeout", "unavailable", "isolation_unavailable"}:
        return status
    if meta.get("unsupported"):
        return None
    return None


def _preview_requires_artifacts(kind: str, meta: dict) -> bool:
    if meta.get("unsupported"):
        return False
    if kind == "office":
        return True
    if kind in {"pdf", "spreadsheet", "image", "archive", "text", "media", "epub"}:
        return True
    return False


def run_preview_job(db: Session, job: FileJob) -> None:
    version_id = uuid.UUID(job.payload_json["version_id"])
    version = db.get(FileVersion, version_id)
    if not version:
        job.state = "failed"
        job.last_error = "version_missing"
        db.add(job)
        return
    publish_token = job.fencing_token
    blob = db.get(FileBlob, version.blob_id)
    raw = s3.get_bytes(blob.bucket, blob.storage_key)
    kind = version.preview_kind or "binary"
    result = process_preview(kind, raw, version.original_name, version.detected_mime)
    version.preview_kind = result.preview_kind
    meta = dict(result.metadata or {})
    fail_code = _preview_failure(meta, result.artifacts)
    if fail_code:
        version.preview_status = "error"
        db.add(version)
        db.add(
            FileDerivative(
                version_id=version.id,
                kind="metadata",
                processor_version=PROCESSOR_VERSION,
                params_hash="",
                status="error",
                metadata_json=meta,
                error_code=fail_code,
            )
        )
        job.state = "failed"
        job.last_error = fail_code
        db.add(job)
        return
    if _preview_requires_artifacts(kind, meta) and not result.artifacts:
        version.preview_status = "error"
        db.add(version)
        job.state = "failed"
        job.last_error = "no_artifacts"
        db.add(job)
        return
    if kind == "office" and not any(a[0] == "office_pdf" for a in result.artifacts):
        version.preview_status = "error"
        db.add(version)
        job.state = "failed"
        job.last_error = "missing_office_pdf"
        db.add(job)
        return
    if meta.get("unsupported"):
        version.preview_status = "unsupported"
        db.add(
            FileDerivative(
                version_id=version.id,
                kind="metadata",
                processor_version=PROCESSOR_VERSION,
                params_hash="",
                status="ready",
                metadata_json=meta,
            )
        )
        db.add(version)
        job.state = "completed"
        job.last_error = None
        db.add(job)
        return
    deriv_bucket = settings.s3_bucket_derivatives
    staged: list[tuple[str, str, str, int]] = []
    staging_keys: list[str] = []
    for artifact_kind, payload, content_type in result.artifacts:
        stage_key = f"staging/{job.id}/{publish_token}/{artifact_kind}"
        s3.put_bytes(deriv_bucket, stage_key, payload, content_type=content_type)
        staging_keys.append(stage_key)
        staged.append((artifact_kind, stage_key, content_type, len(payload)))
    if not _job_publish_gate(db, job, publish_token):
        _abort_superseded_publish(db, job, deriv_bucket, staging_keys)
        return
    for artifact_kind, stage_key, content_type, nbytes in staged:
        key = f"derivatives/{version.id}/{artifact_kind}"
        s3.move_object(deriv_bucket, stage_key, deriv_bucket, key)
        derivative = FileDerivative(
            version_id=version.id,
            kind=artifact_kind,
            processor_version=PROCESSOR_VERSION,
            params_hash="",
            object_key=key,
            content_type=content_type,
            status="ready",
            bytes=nbytes,
            metadata_json=result.metadata,
        )
        db.add(derivative)
    meta_derivative = FileDerivative(
        version_id=version.id,
        kind="metadata",
        processor_version=PROCESSOR_VERSION,
        params_hash="",
        status="ready",
        metadata_json=result.metadata,
    )
    db.add(meta_derivative)
    version.preview_status = "ready"
    db.add(version)
    _index_search(db, version, result.metadata)
    events.emit(
        db,
        event_type="file.preview.ready",
        scope_id=db.get(FileRow, version.file_id).scope_id,
        aggregate_id=str(version.id),
        data={"version_id": str(version.id), "kind": version.preview_kind},
    )
    job.state = "completed"
    db.add(job)


def create_manifest(db: Session, *, scope_id: str, business_ref: str, items: list[dict]) -> FileManifest:
    for item in items:
        version = db.get(FileVersion, uuid.UUID(item["version_id"]))
        if not version:
            raise UfsError("FILE_NOT_FOUND", "Версия не найдена", status=404)
        assert_version_scope(db, version.id, scope_id)
    digest = hashlib.sha256(repr(items).encode()).hexdigest()
    manifest = FileManifest(scope_id=scope_id, business_ref=business_ref, manifest_hash=digest, items_json=items, frozen=True)
    db.add(manifest)
    db.flush()
    return manifest


def list_files(db: Session, scope_id: str, *, cursor: int = 0, limit: int = 50) -> dict:
    limit = min(limit, 100)
    rows = db.scalars(select(FileRow).where(FileRow.scope_id == scope_id).order_by(FileRow.created_at.desc()).offset(cursor).limit(limit + 1)).all()
    items = []
    for row in rows[:limit]:
        version = db.get(FileVersion, row.current_version_id) if row.current_version_id else None
        items.append(
            {
                "file_id": str(row.id),
                "name": row.display_name,
                "version_id": str(version.id) if version else None,
                "preview_status": version.preview_status if version else "pending",
            }
        )
    next_cursor = cursor + limit if len(rows) > limit else None
    return {"items": items, "next_cursor": next_cursor}


def assert_file_scope(db: Session, file_id: uuid.UUID, scope_id: str) -> FileRow:
    row = db.get(FileRow, file_id)
    if not row or row.scope_id != scope_id:
        raise UfsError("FILE_NOT_FOUND", "Файл не найден", status=404)
    return row


def assert_manifest_scope(db: Session, manifest_id: uuid.UUID, scope_id: str) -> FileManifest:
    manifest = db.get(FileManifest, manifest_id)
    if not manifest or manifest.scope_id != scope_id:
        raise UfsError("FILE_NOT_FOUND", "Манифест не найден", status=404)
    return manifest


def assert_version_scope(db: Session, version_id: uuid.UUID, scope_id: str) -> FileVersion:
    version = db.get(FileVersion, version_id)
    if not version:
        raise UfsError("FILE_NOT_FOUND", "Версия не найдена", status=404)
    file_row = db.get(FileRow, version.file_id)
    if not file_row or file_row.scope_id != scope_id:
        raise UfsError("FILE_NOT_FOUND", "Версия не найдена", status=404)
    return version


def assert_version_downloadable(db: Session, version_id: uuid.UUID, scope_id: str) -> FileVersion:
    version = assert_version_scope(db, version_id, scope_id)
    blob = version.blob
    if not blob or blob.scan_status != "clean":
        raise UfsError("SCAN_PENDING", "Файл ещё не прошёл проверку безопасности", status=403)
    return version


def check_completeness(items: list[dict], requirements: list[dict]) -> dict:
    missing = []
    warnings = []
    present_types = {item.get("category") or item.get("kind") for item in items}
    for req in requirements:
        kind = req.get("kind")
        if kind and kind not in present_types:
            missing.append(req)
    return {"complete": not missing, "missing": missing, "warnings": warnings, "auto_approve": False}


def _index_search(db: Session, version: FileVersion, metadata: dict) -> None:
    file_row = db.get(FileRow, version.file_id)
    if not file_row:
        return
    body = (metadata.get("preview") or metadata.get("text") or "")[:500000]
    doc = db.get(FileSearchDoc, version.id) or FileSearchDoc(version_id=version.id, scope_id=file_row.scope_id, name=version.original_name)
    doc.body = body
    doc.name = version.original_name
    db.add(doc)
    from app.semantic import index_semantic

    index_semantic(db, version_id=version.id, scope_id=file_row.scope_id, body=body)


def get_upload_session(db: Session, session_id: uuid.UUID) -> dict:
    session = db.get(UploadSession, session_id)
    if not session:
        raise UfsError("FILE_NOT_FOUND", "Сессия загрузки не найдена", status=404)
    parts = sorted(session.parts, key=lambda p: p.part_no)
    return {
        "upload_id": str(session.id),
        "state": session.state,
        "method": session.upload_method,
        "chunk_size": session.chunk_size,
        "received_bytes": session.received_bytes,
        "expected_bytes": session.expected_bytes,
        "received_parts": [{"part": p.part_no, "etag": p.etag, "size": p.size_bytes} for p in parts],
        "expires_at": session.expires_at.isoformat(),
    }


def get_file_row(db: Session, file_id: uuid.UUID) -> dict:
    row = db.get(FileRow, file_id)
    if not row:
        raise UfsError("FILE_NOT_FOUND", "Файл не найден", status=404)
    version = db.get(FileVersion, row.current_version_id) if row.current_version_id else None
    return {
        "file_id": str(row.id),
        "scope_id": row.scope_id,
        "name": row.display_name,
        "lifecycle": row.lifecycle,
        "current_version_id": str(version.id) if version else None,
        "version": version_descriptor(db, version.id) if version else None,
    }


def sheet_index(db: Session, version_id: uuid.UUID) -> dict:
    meta = _metadata_derivative(db, version_id)
    sheets = meta.get("sheets") or []
    return {
        "items": [
            {"sheet_id": str(i), "name": s.get("name") or f"Sheet{i+1}", "rows": len(s.get("rows") or []), "cols": 30}
            for i, s in enumerate(sheets)
        ]
    }


def sheet_cells(db: Session, version_id: uuid.UUID, sheet_id: str, *, row: int = 0, col: int = 0, rows: int = 100, cols: int = 30) -> dict:
    meta = _metadata_derivative(db, version_id)
    sheets = meta.get("sheets") or []
    try:
        idx = int(sheet_id)
        sheet = sheets[idx]
    except (ValueError, IndexError) as exc:
        raise UfsError("FILE_NOT_FOUND", "Лист не найден", status=404) from exc
    all_rows = sheet.get("rows") or []
    page_rows = min(rows, 100)
    bounded = all_rows[row : row + page_rows]
    cells = []
    for r_offset, r in enumerate(bounded):
        for c_offset, value in enumerate(r[col : col + min(cols, 30)]):
            cells.append({"row": row + r_offset, "col": col + c_offset, "value": value, "cached": True})
    total_rows = len(all_rows)
    next_row = row + len(bounded)
    next_cursor = next_row if next_row < total_rows else None
    return {
        "cells": cells,
        "next_cursor": next_cursor,
        "row": row,
        "total_rows": total_rows,
        "sheet_id": sheet_id,
    }


def _derivative_ready(db: Session, version_id: uuid.UUID, kind: str) -> bool:
    derivative = db.scalars(
        select(FileDerivative).where(
            FileDerivative.version_id == version_id,
            FileDerivative.kind == kind,
            FileDerivative.status == "ready",
        )
    ).first()
    return derivative is not None


def _metadata_derivative(db: Session, version_id: uuid.UUID) -> dict:
    derivative = db.scalars(
        select(FileDerivative).where(FileDerivative.version_id == version_id, FileDerivative.kind == "metadata")
    ).first()
    if derivative and derivative.metadata_json:
        return derivative.metadata_json
    version = db.get(FileVersion, version_id)
    if not version:
        raise UfsError("FILE_NOT_FOUND", "Версия не найдена", status=404)
    raise UfsError("PREVIEW_PENDING", "Предпросмотр ещё не готов", status=202, retryable=True)


def archive_entries(db: Session, version_id: uuid.UUID, *, parent_id: str = "", cursor: int = 0, limit: int = 50) -> dict:
    meta = _metadata_derivative(db, version_id)
    entries = meta.get("entries") or []
    if parent_id:
        entries = [e for e in entries if e.get("parent_id") == parent_id]
    else:
        entries = [e for e in entries if not e.get("parent_id")]
    slice_ = entries[cursor : cursor + limit]
    next_cursor = cursor + limit if len(entries) > cursor + limit else None
    return {"items": slice_, "next_cursor": next_cursor}


def search_scope(db: Session, scope_id: str, query: str, *, mode: str = "metadata", cursor: int = 0, limit: int = 50) -> dict:
    limit = min(limit, 100)
    q = f"%{query.lower()}%"
    active_lifecycle = FileRow.lifecycle == "active"
    if mode == "text":
        versions = db.scalars(
            select(FileVersion)
            .join(FileSearchDoc, FileSearchDoc.version_id == FileVersion.id)
            .join(FileRow, FileRow.id == FileVersion.file_id)
            .where(
                FileSearchDoc.scope_id == scope_id,
                active_lifecycle,
                func.lower(FileSearchDoc.body).like(q),
            )
            .order_by(FileVersion.created_at.desc())
            .offset(cursor)
            .limit(limit + 1)
        ).all()
    else:
        versions = db.scalars(
            select(FileVersion)
            .join(FileRow, FileRow.id == FileVersion.file_id)
            .where(
                FileRow.scope_id == scope_id,
                active_lifecycle,
                or_(func.lower(FileVersion.original_name).like(q), func.lower(FileRow.display_name).like(q)),
            )
            .order_by(FileVersion.created_at.desc())
            .offset(cursor)
            .limit(limit + 1)
        ).all()
    items = []
    for version in versions[:limit]:
        items.append(
            {
                "version_id": str(version.id),
                "name": version.original_name,
                "preview_kind": version.preview_kind,
            }
        )
    next_cursor = cursor + limit if len(versions) > limit else None
    return {"items": items, "next_cursor": next_cursor, "mode": mode}


def set_lifecycle(db: Session, version_id: uuid.UUID, *, target: str, expected_row_version: int | None) -> dict:
    version = db.get(FileVersion, version_id)
    if not version:
        raise UfsError("FILE_NOT_FOUND", "Версия не найдена", status=404)
    file_row = db.get(FileRow, version.file_id)
    if expected_row_version is not None and file_row.row_version != expected_row_version:
        raise UfsError("VERSION_CONFLICT", "Версия состояния устарела", status=409)
    if target not in {"active", "trash"}:
        raise UfsError("UNSUPPORTED_FORMAT", "Недопустимое состояние", status=415)
    if target == "trash" and file_row.legal_hold:
        raise UfsError("POLICY_BLOCKED", "Файл под юридическим hold", status=409)
    if file_row.retention_until and file_row.retention_until > _utcnow() and target == "trash":
        raise UfsError("POLICY_BLOCKED", "Срок хранения ещё не истёк", status=409)
    file_row.lifecycle = target
    file_row.row_version += 1
    db.add(file_row)
    audit(db, actor="system", action=f"lifecycle.{target}", scope_id=file_row.scope_id, entity_id=str(version_id), outcome="ok")
    return {"lifecycle": file_row.lifecycle, "row_version": file_row.row_version}


def set_retention_policy(
    db: Session,
    version_id: uuid.UUID,
    *,
    legal_hold: bool | None = None,
    retention_until: datetime | None = None,
) -> dict:
    version = db.get(FileVersion, version_id)
    if not version:
        raise UfsError("FILE_NOT_FOUND", "Версия не найдена", status=404)
    file_row = db.get(FileRow, version.file_id)
    if legal_hold is not None:
        file_row.legal_hold = bool(legal_hold)
    if retention_until is not None:
        file_row.retention_until = retention_until
    file_row.row_version += 1
    db.add(file_row)
    audit(
        db,
        actor="admin",
        action="retention.update",
        scope_id=file_row.scope_id,
        entity_id=str(version_id),
        outcome="ok",
        details={"legal_hold": file_row.legal_hold, "retention_until": file_row.retention_until.isoformat() if file_row.retention_until else None},
    )
    return {
        "legal_hold": file_row.legal_hold,
        "retention_until": file_row.retention_until.isoformat() if file_row.retention_until else None,
        "row_version": file_row.row_version,
    }


def run_diff_job(db: Session, job: FileJob) -> None:
    from app.processors.diff import process_with_kind

    payload = job.payload_json
    scope_id = payload.get("scope_id")
    version_a = db.get(FileVersion, uuid.UUID(payload["version_a"]))
    version_b = db.get(FileVersion, uuid.UUID(payload["version_b"]))
    if not version_a or not version_b:
        job.state = "failed"
        job.last_error = "version_missing"
        db.add(job)
        return
    if scope_id:
        assert_version_scope(db, version_a.id, scope_id)
        assert_version_scope(db, version_b.id, scope_id)
    elif version_a and version_b:
        row_a = db.get(FileRow, version_a.file_id)
        row_b = db.get(FileRow, version_b.file_id)
        if not row_a or not row_b or row_a.scope_id != row_b.scope_id:
            job.state = "failed"
            job.last_error = "scope_mismatch"
            db.add(job)
            return
    blob_a = db.get(FileBlob, version_a.blob_id)
    blob_b = db.get(FileBlob, version_b.blob_id)
    raw_a = s3.get_bytes(blob_a.bucket, blob_a.storage_key)
    raw_b = s3.get_bytes(blob_b.bucket, blob_b.storage_key)
    diff_kind = payload.get("kind", "text")
    meta_a = meta_b = None
    meta_a = meta_b = None
    if diff_kind == "spreadsheet":
        try:
            if _derivative_ready(db, version_a.id, "metadata"):
                meta_a = _metadata_derivative(db, version_a.id)
            if _derivative_ready(db, version_b.id, "metadata"):
                meta_b = _metadata_derivative(db, version_b.id)
        except UfsError:
            meta_a = meta_b = None
    result = process_with_kind(kind=diff_kind, raw_a=raw_a, raw_b=raw_b, meta_a=meta_a, meta_b=meta_b)
    derivative = FileDerivative(
        version_id=version_b.id,
        kind="diff",
        processor_version=PROCESSOR_VERSION,
        params_hash=diff_kind,
        status="ready",
        metadata_json=result.metadata,
    )
    db.add(derivative)
    job.state = "completed"
    db.add(job)


def run_watermark_job(db: Session, job: FileJob) -> None:
    from app.processors.watermark import process_image

    version_id = uuid.UUID(job.payload_json["version_id"])
    version = db.get(FileVersion, version_id)
    if not version:
        job.state = "failed"
        job.last_error = "version_missing"
        db.add(job)
        return
    publish_token = job.fencing_token
    blob = db.get(FileBlob, version.blob_id)
    raw = s3.get_bytes(blob.bucket, blob.storage_key)
    original_hash = blob.sha256
    result = process_image(raw, text=job.payload_json.get("text", "PREVIEW"))
    deriv_bucket = settings.s3_bucket_derivatives
    stage_key = f"staging/{job.id}/{publish_token}/watermark"
    payload = result.artifacts[0][1]
    s3.put_bytes(deriv_bucket, stage_key, payload, content_type="image/webp")
    if not _job_publish_gate(db, job, publish_token):
        _abort_superseded_publish(db, job, deriv_bucket, [stage_key])
        return
    key = f"derivatives/{version.id}/watermark"
    s3.move_object(deriv_bucket, stage_key, deriv_bucket, key)
    derivative = FileDerivative(
        version_id=version.id,
        kind="watermark",
        processor_version=PROCESSOR_VERSION,
        params_hash=job.payload_json.get("text", "")[:32],
        object_key=key,
        content_type="image/webp",
        status="ready",
        metadata_json={**result.metadata, "original_sha256": original_hash},
    )
    db.add(derivative)
    job.state = "completed"
    db.add(job)


def _archive_extract_bytes(raw: bytes, name: str, entry_id: str) -> bytes:
    import tarfile
    import zipfile
    from io import BytesIO

    lower = name.lower()
    if lower.endswith(".zip") or raw[:2] == b"PK":
        with zipfile.ZipFile(BytesIO(raw)) as zf:
            return zf.read(entry_id)
    if lower.endswith(".7z"):
        import py7zr

        with py7zr.SevenZipFile(io.BytesIO(raw), mode="r") as archive:
            data = archive.read([entry_id])
            if entry_id not in data:
                raise KeyError(entry_id)
            bio = data[entry_id]
            return bio.read() if hasattr(bio, "read") else bytes(bio)
    if lower.endswith(".rar"):
        import rarfile

        with rarfile.RarFile(io.BytesIO(raw)) as rf:
            return rf.read(entry_id)
    if lower.endswith((".tar", ".tgz", ".tar.gz")):
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:*") as tf:
            member = tf.getmember(entry_id)
            f = tf.extractfile(member)
            if not f:
                raise KeyError(entry_id)
            return f.read()
    raise UfsError("UNSUPPORTED_FORMAT", "Архив не поддерживается", status=415)


def run_archive_extract_job(db: Session, job: FileJob) -> None:
    version_id = uuid.UUID(job.payload_json["version_id"])
    entry_id = job.payload_json["entry_id"]
    version = db.get(FileVersion, version_id)
    if not version:
        job.state = "failed"
        job.last_error = "version_missing"
        db.add(job)
        return
    blob = db.get(FileBlob, version.blob_id)
    raw = s3.get_bytes(blob.bucket, blob.storage_key)
    if ".." in entry_id or entry_id.startswith("/"):
        job.state = "failed"
        job.last_error = "ARCHIVE_LIMIT"
        db.add(job)
        return
    try:
        data = _archive_extract_bytes(raw, version.original_name, entry_id)
    except Exception as exc:
        job.state = "failed"
        job.last_error = str(exc)[:200]
        db.add(job)
        return
    if len(data) > settings.file_max_bytes:
        job.state = "failed"
        job.last_error = "ARCHIVE_LIMIT"
        db.add(job)
        return
    child_key = f"quarantine/extract/{version_id}/{uuid.uuid4().hex}"
    s3.put_bytes(settings.s3_bucket_quarantine, child_key, data)
    job.state = "completed"
    job.payload_json = {**job.payload_json, "child_bytes": len(data), "storage_key": child_key}
    db.add(job)


def run_ocr_job(db: Session, job: FileJob) -> None:
    from app.processors.ocr import process_image, process_pdf_page_image

    version_id = uuid.UUID(job.payload_json["version_id"])
    version = db.get(FileVersion, version_id)
    if not version:
        job.state = "failed"
        job.last_error = "version_missing"
        db.add(job)
        return
    blob = db.get(FileBlob, version.blob_id)
    raw = s3.get_bytes(blob.bucket, blob.storage_key)
    if (version.detected_mime or "").startswith("application/pdf") or version.original_name.lower().endswith(".pdf"):
        try:
            import fitz

            doc = fitz.open(stream=raw, filetype="pdf")
            page = doc.load_page(0)
            pix = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
            result = process_pdf_page_image(pix.tobytes("png"))
        except Exception:
            result = process_image(raw)
    else:
        result = process_image(raw)
    derivative = FileDerivative(
        version_id=version.id,
        kind="ocr",
        processor_version=PROCESSOR_VERSION,
        params_hash="",
        status="ready",
        metadata_json=result.metadata,
    )
    db.add(derivative)
    job.state = "completed"
    db.add(job)


def list_file_versions(db: Session, file_id: uuid.UUID, *, cursor: int = 0, limit: int = 50) -> dict:
    limit = min(limit, 100)
    rows = db.scalars(
        select(FileVersion).where(FileVersion.file_id == file_id).order_by(FileVersion.version_no.desc()).offset(cursor).limit(limit + 1)
    ).all()
    items = [
        {
            "version_id": str(v.id),
            "version_no": v.version_no,
            "name": v.original_name,
            "preview_status": v.preview_status,
            "created_at": v.created_at.isoformat(),
        }
        for v in rows[:limit]
    ]
    next_cursor = cursor + limit if len(rows) > limit else None
    return {"items": items, "next_cursor": next_cursor}


def create_link(
    db: Session,
    *,
    scope_id: str,
    permissions: dict,
    expires_at: datetime,
    actor_id: str,
) -> tuple[FileLink, str]:
    token = secrets.token_urlsafe(32)
    digest = hashlib.sha256(token.encode()).hexdigest()
    link = FileLink(
        token_hash=digest,
        scope_id=scope_id,
        permissions_json=permissions,
        expires_at=expires_at,
    )
    db.add(link)
    db.flush()
    audit(db, actor=actor_id, action="link.create", scope_id=scope_id, entity_id=str(link.id), outcome="ok")
    return link, token


def revoke_link(db: Session, link_id: uuid.UUID, *, actor_id: str) -> None:
    link = db.get(FileLink, link_id)
    if not link:
        raise UfsError("FILE_NOT_FOUND", "Ссылка не найдена", status=404)
    link.revoked_at = _utcnow()
    db.add(link)
    events.emit(db, event_type="file.link.revoked", scope_id=link.scope_id, aggregate_id=str(link.id), data={"link_id": str(link.id)})
    audit(db, actor=actor_id, action="link.revoke", scope_id=link.scope_id, entity_id=str(link.id), outcome="ok")


def run_zip_job(db: Session, job: FileJob) -> None:
    manifest_id = uuid.UUID(job.payload_json["manifest_id"])
    manifest = db.get(FileManifest, manifest_id)
    if not manifest or not manifest.items_json:
        job.state = "failed"
        job.last_error = "manifest_missing"
        db.add(job)
        return
    output = io.BytesIO()
    used_names: set[str] = set()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for item in manifest.items_json:
            version = db.get(FileVersion, uuid.UUID(item["version_id"]))
            if not version:
                continue
            blob = db.get(FileBlob, version.blob_id)
            raw = s3.get_bytes(blob.bucket, blob.storage_key)
            name = item.get("display_name") or version.original_name
            base = name
            counter = 1
            while name in used_names:
                stem, dot, ext = base.rpartition(".")
                name = f"{stem}_{counter}{dot}{ext}" if dot else f"{base}_{counter}"
                counter += 1
            used_names.add(name)
            archive.writestr(name, raw)
    payload = output.getvalue()
    publish_token = job.fencing_token
    deriv_bucket = settings.s3_bucket_derivatives
    stage_key = f"staging/{job.id}/{publish_token}/manifest.zip"
    s3.put_bytes(deriv_bucket, stage_key, payload, content_type="application/zip")
    if not _job_publish_gate(db, job, publish_token):
        _abort_superseded_publish(db, job, deriv_bucket, [stage_key])
        return
    key = f"derivatives/manifests/{manifest_id}.zip"
    s3.move_object(deriv_bucket, stage_key, deriv_bucket, key)
    derivative = FileDerivative(
        version_id=uuid.UUID(manifest.items_json[0]["version_id"]) if manifest.items_json else manifest_id,
        kind="manifest_zip",
        processor_version=PROCESSOR_VERSION,
        params_hash=manifest.manifest_hash,
        object_key=key,
        content_type="application/zip",
        status="ready",
        bytes=len(payload),
        metadata_json={"manifest_id": str(manifest_id)},
    )
    db.add(derivative)
    job.state = "completed"
    db.add(job)


def run_maintenance_job(db: Session, job: FileJob) -> None:
    import json as _json

    kind = job.payload_json.get("kind", "")
    dry_run = bool(job.payload_json.get("dry_run", True))
    summary = {"kind": kind, "dry_run": dry_run, "actions": []}
    if kind == "purge_derivatives":
        trash_files = db.scalars(
            select(FileRow).where(FileRow.lifecycle == "trash", FileRow.legal_hold.is_(False))
        ).all()
        deriv_deleted = 0
        skipped_hold = int(
            db.scalar(
                select(func.count()).select_from(FileRow).where(FileRow.lifecycle == "trash", FileRow.legal_hold.is_(True))
            )
            or 0
        )
        if dry_run:
            summary["actions"].append("purge_derivatives_dry_run")
            summary["trash_files"] = len(trash_files)
            summary["skipped_legal_hold"] = skipped_hold
        else:
            for row in trash_files:
                versions = db.scalars(select(FileVersion).where(FileVersion.file_id == row.id)).all()
                for version in versions:
                    for deriv in db.scalars(
                        select(FileDerivative).where(FileDerivative.version_id == version.id)
                    ).all():
                        if deriv.object_key:
                            try:
                                s3.delete_object(settings.s3_bucket_derivatives, deriv.object_key)
                            except Exception:
                                pass
                        db.delete(deriv)
                        deriv_deleted += 1
            summary["actions"].append("purge_derivatives_executed")
            summary["derivatives_deleted"] = deriv_deleted
            summary["skipped_legal_hold"] = skipped_hold
    if kind == "retention_enforce":
        now = _utcnow()
        rows = db.scalars(
            select(FileRow).where(
                FileRow.legal_hold.is_(False),
                FileRow.retention_until.is_not(None),
                FileRow.retention_until < now,
                FileRow.lifecycle == "active",
            )
        ).all()
        if dry_run:
            summary["actions"].append("retention_enforce_dry_run")
            summary["candidates"] = len(rows)
        else:
            for row in rows:
                row.lifecycle = "trash"
                row.row_version += 1
                db.add(row)
            summary["actions"].append("retention_enforce_executed")
            summary["moved_to_trash"] = len(rows)
    if kind == "backup_restore_rehearsal":
        from app.backup import pg_restore_rehearsal

        report = pg_restore_rehearsal(dry_run=dry_run, full_restore=not dry_run)
        summary["actions"].extend(report.get("actions") or [])
        summary["restore"] = report
    elif kind in {"backup_metadata", "backup_database"}:
        counts = {
            "file_rows": int(db.scalar(select(func.count()).select_from(FileRow)) or 0),
            "file_versions": int(db.scalar(select(func.count()).select_from(FileVersion)) or 0),
            "file_blobs": int(db.scalar(select(func.count()).select_from(FileBlob)) or 0),
            "file_jobs": int(db.scalar(select(func.count()).select_from(FileJob)) or 0),
        }
        summary["counts"] = counts
        snapshot = _json.dumps({"ts": _utcnow().isoformat(), "counts": counts}, ensure_ascii=False).encode()
        if dry_run:
            summary["actions"].append("metadata_snapshot_dry_run")
        else:
            key = f"backups/metadata-{job.id}.json"
            s3.put_bytes(settings.s3_bucket_derivatives, key, snapshot, content_type="application/json")
            summary["actions"].append("metadata_snapshot_written")
            summary["object_key"] = key
        if kind == "backup_database" and not dry_run:
            import os
            import shutil
            import subprocess

            db_url = (os.environ.get("UFS_DATABASE_URL") or settings.database_url).replace(
                "postgresql+psycopg://", "postgresql://"
            )
            if shutil.which("pg_dump") and db_url.startswith("postgresql"):
                dump = subprocess.run(
                    ["pg_dump", db_url, "--format=custom", "--no-owner", "--no-acl"],
                    capture_output=True,
                    timeout=600,
                )
                dump_ok = dump.returncode == 0 and bool(dump.stdout)
                if dump_ok:
                    pg_key = f"backups/pg-{job.id}.dump"
                    s3.put_bytes(settings.s3_bucket_derivatives, pg_key, dump.stdout, content_type="application/octet-stream")
                    summary["pg_dump_key"] = pg_key
                    summary["actions"].append("pg_dump_written")
                    offsite = (settings.backup_offsite_bucket or "").strip()
                    if offsite:
                        s3.put_bytes(offsite, pg_key, dump.stdout, content_type="application/octet-stream")
                        summary["pg_dump_offsite_bucket"] = offsite
                        summary["actions"].append("pg_dump_offsite_written")
                else:
                    summary["actions"].append("pg_dump_failed")
                    summary["pg_dump_error"] = (dump.stderr or b"").decode("utf-8", errors="replace")[:500]
            else:
                summary["actions"].append("pg_dump_skipped")
    backup_failed = (
        kind == "backup_database"
        and not dry_run
        and "pg_dump_failed" in summary.get("actions", [])
    )
    job.state = "failed" if backup_failed else "completed"
    job.last_error = summary.get("pg_dump_error") if backup_failed else None
    job.payload_json = {**job.payload_json, "report": summary}
    db.add(job)


def admin_metrics(db: Session) -> dict:
    from app.models import ScopeQuota

    queued = db.scalar(select(func.count()).select_from(FileJob).where(FileJob.state == "queued")) or 0
    processing = db.scalar(select(func.count()).select_from(FileJob).where(FileJob.state == "processing")) or 0
    failed = db.scalar(select(func.count()).select_from(FileJob).where(FileJob.state == "failed")) or 0
    used = db.scalar(select(func.coalesce(func.sum(ScopeQuota.used_bytes), 0))) or 0
    reserved = db.scalar(select(func.coalesce(func.sum(ScopeQuota.reserved_bytes), 0))) or 0
    return {
        "jobs": {"queued": queued, "processing": processing, "failed": failed},
        "storage": {"used_bytes": int(used), "reserved_bytes": int(reserved), "scope_quota_bytes": settings.scope_quota_bytes},
        "timestamp": _utcnow().isoformat(),
    }