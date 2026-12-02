"""Загрузка чека через Bot API (Mini App → file_id)."""

from __future__ import annotations

from aiogram import Bot
from aiogram.types import BufferedInputFile


async def store_receipt_in_telegram(
    bot: Bot,
    customer_telegram_id: int,
    raw: bytes,
    filename: str,
    *,
    as_photo: bool,
) -> tuple[str, str]:
    """
    Кладёт файл в Telegram и возвращает (file_id, kind).
    Служебное сообщение удаляется сразу после получения file_id.
    """
    buf = BufferedInputFile(raw, filename=filename)
    if as_photo:
        msg = await bot.send_photo(
            customer_telegram_id, buf, disable_notification=True
        )
        file_id = msg.photo[-1].file_id
        kind = "photo"
    else:
        msg = await bot.send_document(
            customer_telegram_id, buf, disable_notification=True
        )
        file_id = msg.document.file_id  # type: ignore[union-attr]
        kind = "file"
    try:
        await msg.delete()
    except Exception:
        pass
    return file_id, kind