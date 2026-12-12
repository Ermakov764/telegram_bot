from aiogram import Router

from bot.config import settings

from bot.handlers import common, customer, executor, lifecycle, manager
from bot import manager_stage_specs, executor_payout, customer_disputes, executor_difficulty

routers: list[Router] = [
    lifecycle.router,
    manager_stage_specs.router,
    executor_payout.router,
    customer_disputes.router,
    executor_difficulty.router,
    common.router,
    manager.router,
    executor.router,
    customer.router,
]

if settings.manager_shifts_enabled:
    from bot.handlers import manager_shift

    routers.insert(6, manager_shift.router)
