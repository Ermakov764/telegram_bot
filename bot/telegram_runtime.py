"""Telegram polling and the background workers that share its bot session."""
import asyncio
from collections.abc import Sequence

from aiogram import Bot, Dispatcher, Router


async def run_polling(
    bot: Bot,
    routers: Sequence[Router],
) -> None:
    from bot.executor_notify import notification_retry_loop
    from bot.order_reminders import reminder_loop

    from bot.crm_unit_of_work import TelegramCRMTransaction

    from bot.fsm_storage import build_fsm_storage

    dispatcher = Dispatcher(storage=build_fsm_storage())
    dispatcher.update.outer_middleware(TelegramCRMTransaction())
    tasks: list[asyncio.Task] = []
    try:
        for router in routers:
            dispatcher.include_router(router)
        tasks.append(asyncio.create_task(reminder_loop(bot), name="order-reminders"))
        tasks.append(asyncio.create_task(notification_retry_loop(bot), name="telegram-notifications"))
        # The caller owns the session and closes it after all workers have stopped.
        await dispatcher.start_polling(bot, close_bot_session=False)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
