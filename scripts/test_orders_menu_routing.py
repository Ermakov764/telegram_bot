"""Shared orders button must reach the handler for the active role."""
import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aiogram import Bot, Dispatcher
from aiogram.types import Message, Chat, User, Update
from bot.handlers import routers, customer, executor


async def main():
    dispatcher = Dispatcher()
    for router in routers:
        dispatcher.include_router(router)
    customer_handler = next(h for h in customer.router.message.handlers if h.callback == customer.my_orders)
    executor_handler = next(h for h in executor.router.message.handlers if h.callback == executor.my_orders)
    customer_call, executor_call = AsyncMock(), AsyncMock()
    bot = Bot('123456:test')
    try:
        with patch.object(customer_handler, 'callback', customer_call), patch.object(executor_handler, 'callback', executor_call):
            for i, role in enumerate(('customer', 'executor', 'customer')):
                with patch.object(executor.store, 'get_role', return_value=role):
                    message = Message(message_id=i+1, date=datetime.now(timezone.utc), chat=Chat(id=10, type='private'), from_user=User(id=10, is_bot=False, first_name='Test'), text='Мои заказы')
                    await dispatcher.feed_update(bot, Update(update_id=i+1, message=message))
        assert customer_call.await_count == 2, customer_call.await_count
        assert executor_call.await_count == 1, executor_call.await_count
        print('PASS: orders routing for customer, executor and switching back to customer')
    finally:
        await bot.session.close()


asyncio.run(main())
