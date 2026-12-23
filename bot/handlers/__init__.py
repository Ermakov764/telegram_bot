from aiogram import Router

from bot.handlers import administrator, common, customer, executor, lifecycle, manager
from bot import manager_stage_specs, executor_payout, customer_disputes, executor_difficulty

routers: list[Router] = [
    lifecycle.router,
    manager_stage_specs.router,
    executor_payout.router,
    customer_disputes.router,
    executor_difficulty.router,
    common.router,
    administrator.router,
    manager.router,
    executor.router,
    customer.router,
]
