#!/usr/bin/env python3
"""Альбомы группируются и подтверждаются один раз."""
import asyncio
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot.storage as storage
import bot.handlers.executor as executor
import bot.media_group_buffer as buffer
from bot.config import settings

async def main():
    with tempfile.TemporaryDirectory() as tmp:
        storage.DATA_DIR = Path(tmp); storage.DATA_FILE = Path(tmp) / 'store.json'
        settings.executor_telegram_ids = '3'
        st = storage.MemoryStore(); storage.store = st; executor.store = st
        order = storage.OrderDraft(id='order', application_id='app', customer_telegram_id=1, manager_telegram_id=2, executor_telegram_id=3, status='in_progress')
        st.orders[order.id] = order; st.roles[3] = 'executor'
        callbacks=[]; buffer.schedule_media_group=lambda message, cb: callbacks.append(cb)
        class Bot:
            def __init__(self): self.sent=[]
            async def send_message(self, uid, text): self.sent.append((uid, text))
        bot=Bot()
        class Msg:
            from_user=SimpleNamespace(id=3); media_group_id='album'; document=None
            def __init__(self, i):
                self.photo=[SimpleNamespace(file_id=f'photo{i}')]; self.message_id=i; self.caption='подпись' if i==1 else None; self.bot=bot; self.acks=[]
            async def answer(self, text, **kwargs): self.acks.append(text)
        batch=[Msg(1),Msg(2),Msg(3)]
        class State:
            def __init__(self): self.data={'executor_order_id':'order','submission_order':'order','submission_files':[],'submission_comment':''}
            async def get_data(self): return self.data.copy()
            async def update_data(self, **kw): self.data.update(kw)
            async def get_state(self): return executor.WorkSubmission.collecting.state
        state=State()
        await executor.executor_album(batch[0], state)
        await callbacks.pop()(batch)
        assert len(st.executor_conversation('order'))==3
        assert all(r['media_group_id']=='album' for r in st.executor_conversation('order'))
        assert len(batch[-1].acks)==1 and len(bot.sent)==1
        await executor.collect_submission_album(batch[0], state)
        await callbacks.pop()(batch)
        assert len(state.data['submission_files'])==3 and state.data['submission_comment']=='подпись'
        assert len(batch[-1].acks)==2
    print('OK: executor chat and submission albums')

if __name__ == '__main__': asyncio.run(main())
