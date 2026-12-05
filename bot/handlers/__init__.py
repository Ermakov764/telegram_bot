from aiogram import Router

from bot.handlers import common, customer, executor, forum, manager
from bot import executor_payout

routers: list[Router] = [
    executor_payout.router,
    forum.router,
    common.router,
    manager.router,
    executor.router,
    customer.router,
]