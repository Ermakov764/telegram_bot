"""Service-to-service authentication for the Telegram Service.

A call is accepted only when every check passes, in this order: the key id is configured and
not revoked; the timestamp is inside the skew window; the body hash matches; the HMAC over
method, path, body hash, acting user, timestamp, nonce and key id is valid; the nonce was never
used; the key scope covers the operation; the acting user has a live CRM role that is not
administration; for actor-bound operations a session issued through the same key is valid.
Every decision is written to crm_service_audit in its own committed transaction.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError

from bot import crm_db
from bot.config import settings
from bot.crm_service_models import ServiceAudit, ServiceKeyRevocation, ServiceNonce, ServiceSession
from bot.observability import add_metric, request_id as current_request_id
from services.telegram_service.signing import (
    HEADER_ACTOR, HEADER_BODY_SHA256, HEADER_KEY_ID, HEADER_NONCE, HEADER_SESSION,
    HEADER_SIGNATURE, HEADER_TIMESTAMP, SIGNED_HEADERS, canonical_string, sign,
)

log = logging.getLogger("service_auth")

ADMIN_ROLES = frozenset({"administrator", "superuser"})
RESERVED_SCOPE_PREFIXES = frozenset({"admin", "superuser", "finance", "owner"})
MIN_SECRET_BYTES = 32
NONCE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
SESSION_FAILURES = frozenset({"session_invalid", "session_expired", "session_revoked", "session_required"})


@dataclass(frozen=True)
class ServiceKey:
    kid: str
    service: str
    secret: bytes
    scopes: frozenset[str]


@dataclass(frozen=True)
class ServiceCall:
    kid: str
    service: str
    operation: str
    acting_user_id: int
    role: str
    request_id: str


def parse_service_keys(raw: str) -> dict[str, ServiceKey]:
    if not raw.strip():
        return {}
    keys: dict[str, ServiceKey] = {}
    for item in json.loads(raw):
        kid = str(item["kid"]).strip()
        secret = str(item["secret"]).encode("utf-8")
        scopes = frozenset(str(scope) for scope in item.get("scopes", []))
        if not kid or len(secret) < MIN_SECRET_BYTES:
            raise ValueError(f"service key {kid!r}: secret must be at least {MIN_SECRET_BYTES} bytes")
        reserved = sorted(scope for scope in scopes if scope.split(".", 1)[0] in RESERVED_SCOPE_PREFIXES)
        if reserved:
            raise ValueError(f"service key {kid!r}: scopes {reserved} are reserved for CRM staff channels")
        if kid in keys:
            raise ValueError(f"duplicate service key id {kid!r}")
        keys[kid] = ServiceKey(kid=kid, service=str(item["service"]), secret=secret, scopes=scopes)
    return keys


def service_keys() -> dict[str, ServiceKey]:
    return parse_service_keys(settings.crm_service_keys_json)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _deny(status: int, code: str, message: str) -> None:
    raise HTTPException(status, detail={"code": code, "message": message})


def _actor_role(telegram_id: int) -> str:
    from bot.contract_api import _role
    from bot.webapp_auth import WebAppUser

    return _role(WebAppUser(telegram_id=telegram_id, username=None))


def _consume_nonce(kid: str, nonce: str) -> bool:
    now = _now()
    horizon = now - timedelta(seconds=2 * settings.service_request_max_skew_seconds + 300)
    try:
        with crm_db.independent_session() as db, db.begin():
            db.execute(delete(ServiceNonce).where(ServiceNonce.created_at < horizon))
            db.add(ServiceNonce(nonce=nonce, kid=kid, created_at=now))
    except IntegrityError:
        return False
    return True


def _key_revoked(kid: str) -> bool:
    with crm_db.independent_session() as db:
        return db.get(ServiceKeyRevocation, kid) is not None


def _check_session(token: str, *, kid: str, telegram_id: int) -> None:
    with crm_db.independent_session() as db:
        row = db.get(ServiceSession, _token_hash(token))
    if row is None or row.kid != kid or row.telegram_id != telegram_id:
        _deny(401, "session_invalid", "Сессия недействительна для этого вызова")
    if row.revoked_at is not None:
        _deny(401, "session_revoked", "Сессия отозвана")
    if row.expires_at <= _now():
        _deny(401, "session_expired", "Сессия истекла, требуется новая")


def _verify_envelope(request: Request, body: bytes) -> tuple[ServiceKey, int, str]:
    """Verify headers, key, revocation, timestamp, body hash, signature and nonce format.

    Does not consume the nonce, check scope, role or session, so a replayed
    idempotent command can be authenticated without duplicating side effects.
    """
    headers = request.headers
    missing = [name for name in SIGNED_HEADERS if not headers.get(name)]
    if missing:
        _deny(401, "missing_service_auth", "Не переданы заголовки межсервисной аутентификации")
    kid = headers[HEADER_KEY_ID]
    key = service_keys().get(kid)
    if key is None:
        _deny(401, "unknown_key", "Ключ межсервисной аутентификации не настроен")
    if _key_revoked(kid):
        _deny(401, "key_revoked", "Ключ межсервисной аутентификации отозван")
    try:
        timestamp = int(headers[HEADER_TIMESTAMP])
        acting = int(headers[HEADER_ACTOR])
    except ValueError:
        _deny(401, "bad_envelope", "Некорректные временная метка или идентификатор пользователя")
    if abs(int(_now().timestamp()) - timestamp) > settings.service_request_max_skew_seconds:
        _deny(401, "stale_timestamp", "Временная метка вне допустимого окна")
    digest = hashlib.sha256(body).hexdigest()
    if not hmac.compare_digest(digest, headers[HEADER_BODY_SHA256]):
        _deny(401, "body_mismatch", "Хеш тела запроса не совпадает")
    path = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    canonical = canonical_string(
        method=request.method, path=path, body_sha256_hex=digest, acting_user_id=acting,
        timestamp=timestamp, nonce=headers[HEADER_NONCE], kid=kid,
    )
    if not hmac.compare_digest(sign(key.secret, canonical), headers[HEADER_SIGNATURE]):
        _deny(401, "bad_signature", "Подпись запроса не совпадает")
    nonce = headers[HEADER_NONCE]
    if not NONCE_PATTERN.match(nonce):
        _deny(401, "bad_nonce", "Некорректный nonce")
    return key, acting, nonce


def verify_replay_signature(request: Request, body: bytes) -> int | None:
    """Authenticate an idempotent replay without consuming a nonce."""
    try:
        _key, acting, _nonce = _verify_envelope(request, body)
    except HTTPException:
        return None
    return acting


def _check(request: Request, body: bytes, operation: str, needs_session: bool) -> ServiceCall:
    headers = request.headers
    request_id = current_request_id() or secrets.token_hex(8)
    key, acting, nonce = _verify_envelope(request, body)
    kid = key.kid
    if not _consume_nonce(kid, nonce):
        _deny(401, "replay", "Запрос уже был принят")
    if operation not in key.scopes:
        _deny(403, "scope_denied", "Ключ не имеет права на эту операцию")
    from services.telegram_service.protocol import INGRESS_SCOPE

    if operation == INGRESS_SCOPE:
        if key.service != "telegram-service":
            _deny(403, "service_denied", "Only Telegram transport can submit updates")
        # Ingress accepts /start before a CRM role exists. It only stores an event.
        # Business authorization is checked by the CRM workflow at processing time.
        return ServiceCall(kid=kid, service=key.service, operation=operation,
                           acting_user_id=acting, role="", request_id=request_id)
    role = _actor_role(acting)
    if not role and operation != "role.select":
        _deny(403, "actor_not_authorized", "Пользователь не имеет действующей роли в CRM")
    if role in ADMIN_ROLES:
        _deny(403, "admin_channel_forbidden", "Сервисный канал не действует от имени администрирования")
    if needs_session:
        token = headers.get(HEADER_SESSION, "")
        if not token:
            _deny(401, "session_required", "Нужна пользовательская сессия")
        _check_session(token, kid=kid, telegram_id=acting)
    return ServiceCall(kid=kid, service=key.service, operation=operation,
                       acting_user_id=acting, role=role, request_id=request_id)


def _audit(*, kid: str, operation: str, acting_user_id: int | None, outcome: str,
           reason: str, request_id: str, status_code: int) -> None:
    with crm_db.independent_session() as db, db.begin():
        db.add(ServiceAudit(
            created_at=_now(), kid=kid[:64], operation=operation[:80], acting_user_id=acting_user_id,
            outcome=outcome, reason=reason[:64], request_id=request_id[:64], status_code=status_code,
        ))


def _safe_int(value: str | None) -> int | None:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


async def authenticate(request: Request, operation: str, *, needs_session: bool) -> ServiceCall:
    body = await request.body()
    kid = request.headers.get(HEADER_KEY_ID, "")
    acting = _safe_int(request.headers.get(HEADER_ACTOR))
    request_id = current_request_id() or secrets.token_hex(8)
    try:
        call = _check(request, body, operation, needs_session)
    except HTTPException as exc:
        code = exc.detail.get("code", "denied") if isinstance(exc.detail, dict) else "denied"
        add_metric("service_auth_denied_total", reason=code)
        log.warning("service call denied: operation=%s reason=%s status=%s", operation, code, exc.status_code)
        try:
            _audit(kid=kid, operation=operation, acting_user_id=acting, outcome="denied",
                   reason=code, request_id=request_id, status_code=exc.status_code)
        except Exception:
            log.exception("service audit write failed for denied call")
        raise
    _audit(kid=call.kid, operation=operation, acting_user_id=call.acting_user_id, outcome="allowed",
           reason="ok", request_id=call.request_id, status_code=200)
    add_metric("service_auth_allowed_total", operation=operation)
    return call


def audit_route_denial(call: ServiceCall, *, reason: str, status_code: int) -> None:
    add_metric("service_route_denied_total", reason=reason)
    _audit(kid=call.kid, operation=call.operation, acting_user_id=call.acting_user_id, outcome="denied",
           reason=reason, request_id=call.request_id, status_code=status_code)


def issue_session(*, kid: str, telegram_id: int) -> tuple[str, datetime]:
    token = secrets.token_urlsafe(32)
    now = _now()
    expires = now + timedelta(seconds=settings.crm_session_ttl_seconds)
    with crm_db.independent_session() as db, db.begin():
        db.add(ServiceSession(
            token_hash=_token_hash(token), telegram_id=telegram_id, kid=kid,
            created_at=now, expires_at=expires,
        ))
    return token, expires


def revoke_session(token: str) -> bool:
    with crm_db.independent_session() as db, db.begin():
        row = db.get(ServiceSession, _token_hash(token))
        if row is None or row.revoked_at is not None:
            return False
        row.revoked_at = _now()
        return True


def revoke_user_sessions(telegram_id: int) -> int:
    with crm_db.independent_session() as db, db.begin():
        rows = db.query(ServiceSession).filter(
            ServiceSession.telegram_id == telegram_id, ServiceSession.revoked_at.is_(None),
        ).all()
        for row in rows:
            row.revoked_at = _now()
        return len(rows)


def revoke_key(kid: str, reason: str) -> None:
    with crm_db.independent_session() as db, db.begin():
        if db.get(ServiceKeyRevocation, kid) is None:
            db.add(ServiceKeyRevocation(kid=kid, revoked_at=_now(), reason=reason[:200]))


def restore_key(kid: str) -> None:
    with crm_db.independent_session() as db, db.begin():
        row = db.get(ServiceKeyRevocation, kid)
        if row is not None:
            db.delete(row)
