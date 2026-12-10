from aiogram import Router

from bot.handlers import common, customer, executor, forum, lifecycle, manager, manager_shift
from bot import manager_stage_specs, executor_payout, customer_disputes, executor_difficulty

routers: list[Router] = [
    lifecycle.router,
    manager_stage_specs.router,
    executor_payout.router,
    customer_disputes.router,
    executor_difficulty.router,
    forum.router,
    common.router,
    manager_shift.router,
    manager.router,
    executor.router,
    customer.router,
]