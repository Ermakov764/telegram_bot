"""UFS-first upload helpers (fail-closed when UFS_ENABLED)."""

from __future__ import annotations

import asyncio

from fastapi import HTTPException

from bot.file_service_client import FileServiceError, ufs_enabled, upload_bytes


async def mirror_to_ufs_or_fail(
    *,
    scope_id: str,
    actor_id: str,
    name: str,
    raw: bytes,
    idempotency_key: str,
    source: str,
) -> str:
    if not ufs_enabled():
        return ""
    try:
        return await asyncio.to_thread(
            upload_bytes,
            scope_id=scope_id,
            actor_id=str(actor_id),
            name=name,
            raw=raw,
            idempotency_key=idempotency_key,
            source=source,
        )
    except FileServiceError as exc:
        raise HTTPException(exc.status, str(exc)) from exc