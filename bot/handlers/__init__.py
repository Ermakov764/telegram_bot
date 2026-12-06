from aiogram import Router

from bot.handlers import common, customer, executor, forum, manager
from bot import executor_payout, customer_disputes, executor_difficulty

routers: list[Router] = [
    executor_payout.router,
    customer_disputes.router,
    executor_difficulty.router,
    forum.router,
    common.router,
    manager.router,
    executor.router,
    customer.router,
]