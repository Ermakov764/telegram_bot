#!/usr/bin/env python3
import asyncio
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot.storage as storage
import bot.executor_payout as flow

async def main():
    with tempfile.TemporaryDirectory() as tmp:
        storage.DATA_DIR = Path(tmp); storage.DATA_FILE = Path(tmp) / 'store.json'
        st = storage.MemoryStore(); flow.store = st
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
