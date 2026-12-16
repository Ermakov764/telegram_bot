"""HTTP responses committed together with the corresponding CRM operation."""
from datetime import datetime, timezone
import hashlib

from bot.crm_core_models import ApiReplayRow
from bot.crm_transactions import current_session
from bot.domain_errors import DomainError, ErrorCode


def load_response(key, fingerprint, fallback):
    db = current_session()
    if db is None:
        cached = fallback.get(key)
        if cached and cached[3].get("request_fingerprint") not in (None, fingerprint):
            raise DomainError(ErrorCode.CONFLICT, "Идентификатор использован для другого запроса")
        return cached
    row = db.get(ApiReplayRow, hashlib.sha256(key.encode()).hexdigest())
    if row is None:
        return None
    if row.fingerprint != fingerprint:
        raise DomainError(ErrorCode.CONFLICT, "Идентификатор использован для другого запроса")
    response = row.response
    return response["status"], response["body"].encode(), response["media_type"], response["actor"]


def save_response(key, fingerprint, response, fallback):
    status, body, media_type, actor = response
    db = current_session()
    if db is None:
        if len(fallback) >= 512:
            for stale in list(fallback)[:128]:
                fallback.pop(stale, None)
        fallback[key] = (status, body, media_type, {**actor, "request_fingerprint": fingerprint})
        return
    db.add(ApiReplayRow(key=hashlib.sha256(key.encode()).hexdigest(), fingerprint=fingerprint,
                        response={"status": status, "body": body.decode(), "media_type": media_type,
                                  "actor": actor}, created_at=datetime.now(timezone.utc)))
    db.flush()
