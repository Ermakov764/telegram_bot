"""Telegram client creation and session ownership for polling and API operations."""

from __future__ import annotations

from contextlib import asynccontextmanager
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import TypeVar

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode


def make_bot(token: str) -> Bot:
    return Bot(
        token=token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )


Result = TypeVar("Result")


@asynccontextmanager
async def bot_session(token: str) -> AsyncIterator[Bot]:
    bot = make_bot(token)
    try:
        yield bot
    finally:
        await bot.session.close()


async def with_bot(operation: Callable[[Bot], Awaitable[Result]]) -> Result:
    """Run an operation and close its Telegram session on success or failure."""
    from fastapi import HTTPException
    from bot.config import settings

    if not settings.bot_token:
        raise HTTPException(500, "BOT_TOKEN не задан")
    async with bot_session(settings.bot_token) as bot:
        return await operation(bot)
