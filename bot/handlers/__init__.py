from aiogram import Router

from bot.handlers import common, customer, executor, forum, manager

routers: list[Router] = [
    forum.router,
    common.router,
    manager.router,
    executor.router,
    customer.router,
]