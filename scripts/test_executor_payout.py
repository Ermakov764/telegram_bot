#!/usr/bin/env python3
import asyncio
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot.storage as storage
import bot.executor_payout as flow
import bot.handlers.executor as executor

async def main():
    with tempfile.TemporaryDirectory() as tmp:
        storage.DATA_DIR = Path(tmp); storage.DATA_FILE = Path(tmp) / 'store.json'
        st = storage.MemoryStore(); flow.store = st
        shared = storage.OrderDraft(id='shared', application_id='x', customer_telegram_id=7, manager_telegram_id=7, executor_telegram_id=7, status='payout_pending')
        st.orders['shared'] = shared
        shared_payout = {'order_id':'shared','status':'pending','amount_kopecks':90000}
        st.executor_payouts.append(shared_payout)
        class NoticeBot:
            def __init__(self): self.sent=[]
            async def send_message(self, uid, text, **kw): self.sent.append(text)
        notices = NoticeBot(); st.roles[7]='customer'
        await flow.notify_payout_started(notices, shared); assert not notices.sent
        st.roles[7]='executor'; await flow.notify_payout_started(notices, shared)
        assert len(notices.sent)==1 and shared_payout.get('executor_request_notified') and not shared_payout.get('manager_request_notified')
        shared_payout.update(status='requisites_confirmed', requisites='тест')
        await flow.notify_requisites_confirmed(notices, shared, shared_payout); assert len(notices.sent)==1
        st.roles[7]='manager'; await flow.notify_payout_started(notices, shared); await flow.notify_requisites_confirmed(notices, shared, shared_payout)
        assert len(notices.sent)==3 and shared_payout.get('manager_confirmed_notified')
        st.executor_payouts.clear(); st.orders.pop('shared')
        order = storage.OrderDraft(id='order', application_id='app', customer_telegram_id=1, manager_telegram_id=2, executor_telegram_id=3, status='delivered', customer_accepted_at=storage.utc_now_iso(), executor_payout_kopecks=90000)
        st.orders[order.id] = order
        assert st.terminalize_order('order', status='closed')[0]
        assert order.status == 'payout_pending' and not st.manager_orders_archive()
        payout = st.executor_payouts[0]
        assert st.complete_executor_payout('order', 2)[0] is None
        payout.update(status='requisites_confirmed', requisites='СБП', receipt={'kind':'photo','file_id':'file'})
        assert st.complete_executor_payout('order', 4)[0] is None
        assert st.complete_executor_payout('order', 2)[0]
        assert order.status == 'closed' and payout['status'] == 'paid' and payout['receipt_pending']
        executor.store = st
        _, archive = executor._executor_orders_page(3, 0, 'archive')
        assert 'выплата' in archive.inline_keyboard[0][0].text
        assert st.complete_executor_payout('order', 2)[0] is None
        class Bot:
            fail = True
            count = 0
            async def send_photo(self, **kw):
                if self.fail: raise RuntimeError('offline')
                self.count += 1
        bot = Bot()
        await flow.send_receipt(bot, order, payout)
        assert payout['receipt_pending']
        bot.fail = False
        await flow.send_receipt(bot, order, payout)
        await flow.send_receipt(bot, order, payout)
        assert bot.count == 1 and not payout['receipt_pending']
        assert storage.MemoryStore().executor_payouts[0]['status'] == 'paid'
    print('OK: archive after confirmed payout, access and receipt retry')

if __name__ == '__main__': asyncio.run(main())
