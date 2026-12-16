"""Backward-compatible re-export of the CRM request signing."""
from services.crm.infrastructure.auth.signing import (  # noqa: F401
    SIGNATURE_VERSION,
    HEADER_KEY_ID,
    HEADER_TIMESTAMP,
    HEADER_NONCE,
    HEADER_ACTOR,
    HEADER_BODY_SHA256,
    HEADER_SIGNATURE,
    HEADER_SESSION,
    HEADER_REQUEST_ID,
    SIGNED_HEADERS,
    body_sha256,
    canonical_string,
    sign,
    signed_headers,
)
