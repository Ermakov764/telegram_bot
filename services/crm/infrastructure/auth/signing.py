"""Request signing shared by the CRM internal API and its Telegram Service client.

Holds no CRM or database dependencies, so the Telegram Service can import it without
importing any storage code.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time

SIGNATURE_VERSION = "v1"
HEADER_KEY_ID = "X-Service-Key-Id"
HEADER_TIMESTAMP = "X-Service-Timestamp"
HEADER_NONCE = "X-Service-Nonce"
HEADER_ACTOR = "X-Acting-User-Id"
HEADER_BODY_SHA256 = "X-Body-SHA256"
HEADER_SIGNATURE = "X-Service-Signature"
HEADER_SESSION = "X-Session-Token"
HEADER_REQUEST_ID = "X-Request-Id"
SIGNED_HEADERS = (
    HEADER_KEY_ID, HEADER_TIMESTAMP, HEADER_NONCE, HEADER_ACTOR, HEADER_BODY_SHA256, HEADER_SIGNATURE,
)


def body_sha256(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def canonical_string(*, method: str, path: str, body_sha256_hex: str, acting_user_id: int,
                     timestamp: int, nonce: str, kid: str) -> str:
    return "\n".join([
        SIGNATURE_VERSION,
        method.upper(),
        path,
        body_sha256_hex,
        str(acting_user_id),
        str(timestamp),
        nonce,
        kid,
    ])


def sign(secret: bytes, canonical: str) -> str:
    return hmac.new(secret, canonical.encode("utf-8"), hashlib.sha256).hexdigest()


def signed_headers(*, method: str, path: str, body: bytes, acting_user_id: int, kid: str,
                   secret: bytes, request_id: str, session_token: str | None = None,
                   timestamp: int | None = None, nonce: str | None = None) -> dict[str, str]:
    stamp = int(time.time()) if timestamp is None else int(timestamp)
    fresh_nonce = nonce or secrets.token_urlsafe(24)
    digest = body_sha256(body)
    canonical = canonical_string(
        method=method, path=path, body_sha256_hex=digest, acting_user_id=acting_user_id,
        timestamp=stamp, nonce=fresh_nonce, kid=kid,
    )
    headers = {
        HEADER_KEY_ID: kid,
        HEADER_TIMESTAMP: str(stamp),
        HEADER_NONCE: fresh_nonce,
        HEADER_ACTOR: str(acting_user_id),
        HEADER_BODY_SHA256: digest,
        HEADER_SIGNATURE: sign(secret, canonical),
        HEADER_REQUEST_ID: request_id,
    }
    if session_token:
        headers[HEADER_SESSION] = session_token
    return headers
