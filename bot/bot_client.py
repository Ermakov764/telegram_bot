"""Telegram client creation and session ownership for polling and API operations."""

from __future__ import annotations

from contextlib import asynccontextmanager
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import TypeVar
import logging

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.methods import AnswerCallbackQuery


log = logging.getLogger(__name__)


class TelegramSession(AiohttpSession):
    """Bound interactive requests without shortening polling or file transfers."""

    async def make_request(self, bot, method, timeout=None):
        if timeout is None:
            if isinstance(method, AnswerCallbackQuery):
                timeout = 3
            elif method.__api_method__ in {
                "getMe", "sendMessage", "editMessageText", "editMessageReplyMarkup",
                "deleteMessage", "deleteMessages", "sendChatAction", "setChatMenuButton",
            }:
                timeout = 10
        try:
            return await super().make_request(bot, method, timeout=timeout)
        except TelegramNetworkError as error:
            log.warning(
                "Telegram network failure method=%s reason=%s",
                method.__api_method__, error.message.replace(bot.token, "[redacted]")[:300],
            )
            raise
        except TelegramBadRequest as error:
            # Durable inbox events can outlive Telegram's callback acknowledgement
            # window. Expiration must not roll back a completed business action.
            if isinstance(method, AnswerCallbackQuery) and (
                "query is too old" in error.message.lower()
                or "query id is invalid" in error.message.lower()
            ):
                return True
            log.warning(
                "Telegram rejected method=%s reason=%s",
                method.__api_method__, error.message.replace(bot.token, "[redacted]")[:300],
            )
            raise


def make_bot(token: str) -> Bot:
    return Bot(
        token=token,
        session=TelegramSession(),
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
