"""Pure envelope verification for service-to-service authentication.

These tests cover the transport-agnostic verifier extracted into
``services.crm.infrastructure.auth.service_auth``; the FastAPI adapter in
``bot.service_auth`` maps the same denial codes to HTTP responses.
"""
import hashlib
import json
from datetime import datetime, timezone

import pytest

from services.crm.infrastructure.auth.service_auth import (
    ServiceAuthDenied,
    ServiceKey,
    parse_service_keys,
    token_hash,
    verify_envelope,
)
from services.telegram_service.signing import (
    HEADER_SIGNATURE,
    HEADER_TIMESTAMP,
    signed_headers,
)

SECRET = "x" * 32
TS = 1_700_000_000


def _key(kid: str = "tg-main", secret: str = SECRET, scopes=("telegram.ingest",)) -> ServiceKey:
    return ServiceKey(kid=kid, service="telegram-service", secret=secret.encode("utf-8"),
                      scopes=frozenset(scopes))


def _envelope(*, body: bytes = b"{}", kid: str = "tg-main", acting: int = 42,
              timestamp: int = TS, nonce: str = "a" * 16) -> dict[str, str]:
    return signed_headers(method="POST", path="/internal/v1/identity/me", body=body,
                          acting_user_id=acting, kid=kid, secret=SECRET.encode("utf-8"),
                          request_id="req-1", timestamp=timestamp, nonce=nonce)


def _verify(headers, body=b"{}", *, keys=None, is_revoked=None, now=None, max_skew_seconds=3600):
    return verify_envelope(
        method="POST", path="/internal/v1/identity/me", headers=headers, body=body,
        keys=keys if keys is not None else {"tg-main": _key()},
        is_revoked=is_revoked if is_revoked is not None else (lambda kid: False),
        max_skew_seconds=max_skew_seconds,
        now=now or datetime.fromtimestamp(TS, tz=timezone.utc),
    )


def test_verify_envelope_accepts_valid_signature():
    key, acting, nonce = _verify(_envelope())
    assert key.kid == "tg-main"
    assert acting == 42
    assert nonce == "a" * 16


def test_verify_envelope_requires_all_headers():
    with pytest.raises(ServiceAuthDenied) as exc:
        _verify({})
    assert (exc.value.status, exc.value.code) == (401, "missing_service_auth")


def test_verify_envelope_rejects_unknown_key():
    with pytest.raises(ServiceAuthDenied) as exc:
        _verify(_envelope(), keys={})
    assert (exc.value.status, exc.value.code) == (401, "unknown_key")


def test_verify_envelope_rejects_revoked_key():
    with pytest.raises(ServiceAuthDenied) as exc:
        _verify(_envelope(), is_revoked=lambda kid: True)
    assert (exc.value.status, exc.value.code) == (401, "key_revoked")


def test_verify_envelope_rejects_bad_envelope():
    headers = _envelope()
    headers[HEADER_TIMESTAMP] = "not-an-int"
    with pytest.raises(ServiceAuthDenied) as exc:
        _verify(headers)
    assert (exc.value.status, exc.value.code) == (401, "bad_envelope")


def test_verify_envelope_rejects_stale_timestamp():
    with pytest.raises(ServiceAuthDenied) as exc:
        _verify(_envelope(), now=datetime.fromtimestamp(TS + 7200, tz=timezone.utc))
    assert (exc.value.status, exc.value.code) == (401, "stale_timestamp")


def test_verify_envelope_rejects_body_mismatch():
    with pytest.raises(ServiceAuthDenied) as exc:
        _verify(_envelope(body=b"{}"), body=b"{}DIFFERENT")
    assert (exc.value.status, exc.value.code) == (401, "body_mismatch")


def test_verify_envelope_rejects_bad_signature():
    headers = _envelope()
    headers[HEADER_SIGNATURE] = "0" * 64
    with pytest.raises(ServiceAuthDenied) as exc:
        _verify(headers)
    assert (exc.value.status, exc.value.code) == (401, "bad_signature")


def test_verify_envelope_rejects_bad_nonce():
    with pytest.raises(ServiceAuthDenied) as exc:
        _verify(_envelope(nonce="short"))
    assert (exc.value.status, exc.value.code) == (401, "bad_nonce")


def test_parse_service_keys_valid():
    raw = json.dumps([{"kid": "tg-main", "service": "telegram-service",
                       "secret": SECRET, "scopes": ["telegram.ingest"]}])
    keys = parse_service_keys(raw)
    assert keys["tg-main"].service == "telegram-service"
    assert keys["tg-main"].scopes == frozenset({"telegram.ingest"})


def test_parse_service_keys_rejects_short_secret():
    raw = json.dumps([{"kid": "tg-main", "service": "telegram-service", "secret": "short"}])
    with pytest.raises(ValueError):
        parse_service_keys(raw)


def test_parse_service_keys_rejects_reserved_scope():
    raw = json.dumps([{"kid": "tg-main", "service": "telegram-service",
                       "secret": SECRET, "scopes": ["admin.anything"]}])
    with pytest.raises(ValueError):
        parse_service_keys(raw)


def test_parse_service_keys_rejects_duplicate():
    raw = json.dumps([
        {"kid": "tg-main", "service": "telegram-service", "secret": SECRET},
        {"kid": "tg-main", "service": "telegram-service", "secret": "y" * 32},
    ])
    with pytest.raises(ValueError):
        parse_service_keys(raw)


def test_token_hash_is_stable_sha256():
    assert token_hash("abc") == hashlib.sha256(b"abc").hexdigest()
