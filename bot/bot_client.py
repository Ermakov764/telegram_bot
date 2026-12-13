"""Единый Bot с HTML parse_mode (как в bot.app)."""

from __future__ import annotations

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode


def make_bot(token: str) -> Bot:
    return Bot(
        token=token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )


async def with_bot(coro):
    """Run an operation and close its Telegram session on success or failure."""
    from fastapi import HTTPException
    from bot.config import settings

    if not settings.bot_token:
        raise HTTPException(500, "BOT_TOKEN не задан")
    bot = make_bot(settings.bot_token)
    try:
        return await coro(bot)
    finally:
        await bot.session.close()
