#!/usr/bin/env python3
"""Проверка сохранения черновика, повторной отправки и доступа к архиву."""
import asyncio
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot.storage as storage
import bot.handlers.executor as executor
from bot.config import settings
from bot.executor_notify import retry_manager_notifications

async def main():
    with tempfile.TemporaryDirectory() as tmp:
        storage.DATA_DIR = Path(tmp)
        storage.DATA_FILE = Path(tmp) / 'store.json'
        settings.executor_telegram_ids = '3'
        st = storage.MemoryStore()
        storage.store = st
        st.roles[3] = 'executor'
        st.orders['order'] = storage.OrderDraft(id='order', application_id='app', customer_telegram_id=1, manager_telegram_id=2, executor_telegram_id=3, status='in_progress')
        st.executor_submission_drafts['order'] = {'files': [{'file_id': 'f'}], 'comment': 'текст'}
        row = st.add_executor_message('order', 'executor', 3, 'привет')
        class Bot:
            fail = True
            sent = []
            async def send_message(self, uid, text):
                if self.fail:
                    raise RuntimeError('temporary failure')
                self.sent.append(uid)
        bot = Bot()
        await retry_manager_notifications(bot, data_store=st)
        loaded = storage.MemoryStore()
        assert loaded.executor_submission_drafts['order']['files'][0]['file_id'] == 'f'
        assert loaded.executor_messages[0]['manager_notification_pending'] == [2]
        bot.fail = False
        await retry_manager_notifications(bot, data_store=loaded)
        await retry_manager_notifications(bot, data_store=loaded)
        assert bot.sent == [2]
        assert not storage.MemoryStore().executor_messages[0]['manager_notification_pending']
        storage.store = loaded
        executor.store = loaded
        loaded.orders['order'].status = 'completed'
        # Используем фактический терминальный статус проекта.
        loaded.orders['order'].status = next(iter(loaded._TERMINAL_ORDER_STATUSES))
        assert executor._executor_order(3, 'order') is None
        assert executor._executor_order(3, 'order', include_closed=True)
        assert executor._executor_order(4, 'order', include_closed=True) is None
    print('OK: persisted drafts, retry and archive access')

if __name__ == '__main__':
    asyncio.run(main())
