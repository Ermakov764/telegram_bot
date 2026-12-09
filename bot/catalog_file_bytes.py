"""Load manager catalog bytes from UFS or Telegram (CRM-08)."""
from __future__ import annotations

import asyncio

from aiogram import Bot

from bot.webapp_files import download_telegram_file


async def download_catalog_item_bytes(bot: Bot | None, app, item: dict) -> tuple[bytes, str, str]:
    ufs_version = item.get("ufs_version_id")
    file_id = str(item.get("file_id") or "")
    if not ufs_version and file_id.startswith("ufs:"):
        ufs_version = file_id.split(":", 1)[1]
    if ufs_version:
        from bot.file_service_client import FileServiceError, fetch_original, ufs_enabled

        if ufs_enabled():
            try:
                data, mime = await asyncio.to_thread(fetch_original, ufs_version, app.id)
            except FileServiceError as exc:
                raise ValueError(str(exc)) from exc
            name = item.get("name") or item.get("file_name") or "file"
            return data, mime, name
    if not file_id or file_id.startswith("ufs:"):
        raise ValueError("FILE_NOT_AVAILABLE")
    if bot is None:
        raise ValueError("BOT_REQUIRED")
    return await download_telegram_file(bot, file_id)