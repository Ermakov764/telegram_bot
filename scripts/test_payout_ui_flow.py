#!/usr/bin/env python3
"""Проверка черновика чека и устаревших реквизитов."""
import asyncio
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot.storage as storage
import bot.executor_payout as flow

class State:
    def __init__(self): self.data = {'payout_order': 'order'}
    async def get_data(self): return self.data
    async def clear(self): self.data = {}
    async def set_state(self, value): pass
    async def update_data(self, **kw): self.data.update(kw)
class Bot:
    async def send_message(self, *a, **k): pass
    async def send_photo(self, *a, **k): pass
class Msg:
    def __init__(self):
        self.from_user = SimpleNamespace(id=2)
        self.document = None
        self.photo = [SimpleNamespace(file_id='photo')]
        self.bot = Bot()
        self.answers = []
    async def answer(self, text, **kw): self.answers.append((text, kw))
class Callback:
    def __init__(self, data, uid=2): self.data=data; self.from_user=SimpleNamespace(id=uid); self.message=Msg(); self.bot=self.message.bot; self.answers=[]
    async def answer(self, text='', **kw): self.answers.append(text)
async def main():
    with tempfile.TemporaryDirectory() as tmp:
        storage.DATA_DIR=Path(tmp); storage.DATA_FILE=Path(tmp)/'store.json'
        st=storage.MemoryStore(); flow.store=st
        order=storage.OrderDraft(id='order', application_id='app', customer_telegram_id=1, manager_telegram_id=2, executor_telegram_id=3, status='payout_pending')
        st.orders[order.id]=order; st.roles[2]='manager'; st.roles[3]='executor'
        payout={'order_id':'order','executor_id':3,'status':'requisites_confirmed','requisites':'СБП 123','requisites_version':'old','amount_kopecks':90000}
        st.executor_payouts.append(payout)
        await flow.receipt_message(Msg(), State())
        draft=payout['receipt_draft']; assert order.status == 'payout_pending' and not payout.get('receipt')
        stale=Callback(f"payexec:commit:order:{draft['version']}", uid=3)
        await flow.payout_callback(stale, State()); assert order.status == 'payout_pending'
        payout['requisites_version']='new'
        stale=Callback(f"payexec:commit:order:{draft['version']}")
        await flow.payout_callback(stale, State()); assert order.status == 'payout_pending' and 'устарел' in stale.answers[-1].lower()
        await flow.receipt_message(Msg(), State())
        version=payout['receipt_draft']['version']
        await flow.payout_callback(Callback(f'payexec:commit:order:{version}'), State())
        assert order.status == 'closed' and payout['status'] == 'paid'
    print('OK: receipt staging, authorization and stale requisites')
if __name__ == '__main__': asyncio.run(main())
