"""Upload session lifecycle: parts, quarantine, completion and cleanup."""

from __future__ import annotations

import hashlib
import io
import tempfile
import uuid
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import events
from app.config import settings
from app.errors import UfsError
from app.models import (
    FileBlob,
    FileRow,
    FileVersion,
    UploadPart,
    UploadSession,
)
from app.processors.registry import preview_kind_for_mime
from app.processors.types import PROCESSOR_VERSION
from app.security.limits import assert_upload_size, commit_scope_quota, release_scope_quota, reserve_scope_quota, upload_not_expired
from app.security.mime import detect_mime, is_blocked_mime
from app.security.scanner import scan_stream
from app.storage import s3

from app.domain_common import _utcnow, audit
from app.domain_jobs import enqueue_job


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
    mime, engine = _inspect_upload(db, session)
    size_bytes = session.expected_bytes
    blob = _promote_clean_blob(db, session, digest, size_bytes, engine)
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



def _inspect_upload(db: Session, session: UploadSession):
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
    return mime, engine



def _promote_clean_blob(db: Session, session: UploadSession, digest: str, size_bytes: int, engine: str):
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
    return blob
