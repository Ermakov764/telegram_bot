"""Compatibility launcher for the standalone Telegram service."""
import asyncio
from services.telegram_service.__main__ import run
from services.telegram_service.app import configure_logging

if __name__ == "__main__":
    configure_logging()
    asyncio.run(run())
