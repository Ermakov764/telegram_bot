"""FSM storage for the Telegram Service.

Dialog state is technical and recoverable: it lives in Redis. Drafts, orders, messages and
files are stored in PostgreSQL and UFS, so losing Redis only resets the current step.
"""
import logging

from aiogram.fsm.storage.base import BaseStorage
from aiogram.fsm.storage.memory import MemoryStorage

from bot.config import settings

log = logging.getLogger(__name__)


def build_fsm_storage() -> BaseStorage:
    url = (settings.redis_url or "").strip()
    if url:
        from aiogram.fsm.storage.redis import RedisStorage
        from redis.asyncio import Redis

        return RedisStorage(Redis.from_url(url))
    if settings.webapp_production:
        raise SystemExit("REDIS_URL is required in production: FSM must not live in process memory")
    log.warning("REDIS_URL is not set: FSM state lives in process memory and is lost on restart")
    return MemoryStorage()
