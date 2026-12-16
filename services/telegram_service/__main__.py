"""Executable service with graceful SIGTERM shutdown."""
import asyncio
import signal
from .app import main, configure_logging


async def run():
    task = asyncio.current_task()
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGTERM, task.cancel)
    try:
        await main()
    except asyncio.CancelledError:
        pass
    finally:
        loop.remove_signal_handler(signal.SIGTERM)


if __name__ == "__main__":
    configure_logging()
    asyncio.run(run())
