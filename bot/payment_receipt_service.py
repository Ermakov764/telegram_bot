"""Receipt upload lifecycle and storage, independent of HTTP routes."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from bot.domain_models import utc_now_iso


def payment_receipt_uploads(app) -> dict[str, dict[str, Any]]:
    """Persisted uploads survive restarts and are shared through store.json."""
    uploads = getattr(app, "payment_receipt_uploads", None)
    if not isinstance(uploads, dict):
        uploads = {}
        app.payment_receipt_uploads = uploads
    return uploads


def prune_payment_receipt_uploads(app) -> None:
    uploads = payment_receipt_uploads(app)
    now = datetime.now(timezone.utc)
    for receipt_id, row in list(uploads.items()):
        if row.get("receipt"):
            continue
        try:
            expired = datetime.fromisoformat(str(row.get("expires_at"))) < now
        except (TypeError, ValueError):
            expired = True
        if expired:
            uploads.pop(receipt_id, None)


async def store_uploaded_receipt(
    *,
    raw: bytes,
    filename: str,
    mime: str,
    scope_id: str,
    actor_id: int,
    idempotency_key: str,
    source: str,
) -> dict[str, Any]:
    """Persist an uploaded receipt and return a real Telegram/UFS file reference."""
    from bot.file_service_client import ufs_enabled

    if ufs_enabled():
        from bot.ufs_file_ref import ufs_file_id
        from bot.ufs_upload import mirror_to_ufs_or_fail

        version_id = await mirror_to_ufs_or_fail(
            scope_id=scope_id,
            actor_id=actor_id,
            name=filename,
            raw=raw,
            idempotency_key=idempotency_key,
            source=source,
        )
        file_id = ufs_file_id(version_id)
        kind = "document"
        extra = {"ufs_version_id": version_id}
    else:
        from bot.payment_receipt_upload import store_receipt_in_telegram
        from bot.bot_client import with_bot

        async def upload(bot):
            return await store_receipt_in_telegram(
                bot, actor_id, raw, filename, as_photo=False
            )

        file_id, kind = await with_bot(upload)
        extra = {}
    return {
        "file_id": file_id,
        "kind": kind,
        "name": filename,
        "size": len(raw),
        "mime": mime,
        "at": utc_now_iso(),
        **extra,
    }
