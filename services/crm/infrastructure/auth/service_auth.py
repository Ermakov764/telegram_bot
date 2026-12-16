"""Pure service-to-service signature verification.

No FastAPI, no database, no process configuration. The envelope verifier is a
plain function over primitives so it can be unit-tested and reused by any
transport. The HTTP/Starlette adapter lives in ``bot.service_auth``.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone

from services.telegram_service.signing import (
    HEADER_ACTOR,
    HEADER_BODY_SHA256,
    HEADER_KEY_ID,
    HEADER_NONCE,
    HEADER_SIGNATURE,
    HEADER_TIMESTAMP,
    SIGNED_HEADERS,
    canonical_string,
    sign,
)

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


class ServiceAuthDenied(Exception):
    """A pure rejection reason; the transport maps it to an HTTP response."""

    def __init__(self, status: int, code: str, message: str) -> None:
        self.status = status
        self.code = code
        self.message = message
        super().__init__(message)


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


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verify_envelope(*, method: str, path: str, headers, body: bytes,
                    keys: dict[str, ServiceKey], is_revoked, max_skew_seconds: int,
                    now: datetime | None = None) -> tuple[ServiceKey, int, str]:
    """Verify headers, key, revocation, timestamp, body hash, signature and nonce format.

    Raises ``ServiceAuthDenied`` on the first failing check. The nonce is not
    consumed and scope/role/session are not checked here, so a replayed
    idempotent command can be authenticated without side effects.
    """
    now = now or datetime.now(timezone.utc)
    missing = [name for name in SIGNED_HEADERS if not headers.get(name)]
    if missing:
        raise ServiceAuthDenied(401, "missing_service_auth", "Не переданы заголовки межсервисной аутентификации")
    kid = headers[HEADER_KEY_ID]
    key = keys.get(kid)
    if key is None:
        raise ServiceAuthDenied(401, "unknown_key", "Ключ межсервисной аутентификации не настроен")
    if is_revoked(kid):
        raise ServiceAuthDenied(401, "key_revoked", "Ключ межсервисной аутентификации отозван")
    try:
        timestamp = int(headers[HEADER_TIMESTAMP])
        acting = int(headers[HEADER_ACTOR])
    except ValueError:
        raise ServiceAuthDenied(401, "bad_envelope", "Некорректные временная метка или идентификатор пользователя")
    if abs(int(now.timestamp()) - timestamp) > max_skew_seconds:
        raise ServiceAuthDenied(401, "stale_timestamp", "Временная метка вне допустимого окна")
    digest = hashlib.sha256(body).hexdigest()
    if not hmac.compare_digest(digest, headers[HEADER_BODY_SHA256]):
        raise ServiceAuthDenied(401, "body_mismatch", "Хеш тела запроса не совпадает")
    canonical = canonical_string(
        method=method, path=path, body_sha256_hex=digest, acting_user_id=acting,
        timestamp=timestamp, nonce=headers[HEADER_NONCE], kid=kid,
    )
    if not hmac.compare_digest(sign(key.secret, canonical), headers[HEADER_SIGNATURE]):
        raise ServiceAuthDenied(401, "bad_signature", "Подпись запроса не совпадает")
    nonce = headers[HEADER_NONCE]
    if not NONCE_PATTERN.match(nonce):
        raise ServiceAuthDenied(401, "bad_nonce", "Некорректный nonce")
    return key, acting, nonce
