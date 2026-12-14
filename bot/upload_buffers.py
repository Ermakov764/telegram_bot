"""Bounded multipart reads shared by manager and customer upload routes."""

from pathlib import PurePath

from fastapi import HTTPException

from bot.upload_safety import assert_upload_allowed


async def read_upload_buffers(files, *, limit, size_error):
    buffers = []
    for file in files:
        raw = await file.read(limit + 1)
        if not raw or len(raw) > limit:
            raise HTTPException(413, size_error)
        name = PurePath((file.filename or "file").replace("\\", "/")).name[:200]
        assert_upload_allowed(name, mime=file.content_type or "", raw=raw)
        buffers.append((raw, name))
    return buffers
