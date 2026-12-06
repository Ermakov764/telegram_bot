#!/usr/bin/env python3
import asyncio
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot.storage as storage
from bot.customer_acceptance import send_acceptance_notice, process_acceptances

async def main():
    with tempfile.TemporaryDirectory() as tmp:
        storage.DATA_DIR = Path(tmp)
        storage.DATA_FILE = Path(tmp) / 'store.json'
        st = storage.MemoryStore()
        order = storage.OrderDraft(id='order', application_id='app', customer_telegram_id=1,
            manager_telegram_id=2, executor_telegram_id=3, status='quality_accepted', work_type_code='practice')
        st.orders[order.id] = order
        class Bot:
            fail = True
            sent = []
            async def send_message(self, uid, text, **kwargs):
                if self.fail: raise RuntimeError('offline')
                self.sent.append(uid)
        bot = Bot()
        st.work_submissions.append({'id':'version1', 'order_id':'order', 'status':'accepted', 'files':[{'file_id':'f'}], 'customer_delivered_indices':[0]})
        assert st.advance_order('order', action='deliver_accepted')[0]
        assert st.terminalize_order('order', status='closed')[0] is None
        await send_acceptance_notice(bot, order, st)
        assert order.review_notice_pending and order.review_deadline_at is None
        bot.fail = False
        await send_acceptance_notice(bot, order, st)
        assert not order.review_notice_pending and order.review_deadline_at
        assert st.terminalize_order('order', status='closed')[0] is None
        order.review_deadline_at = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
        st.save()
        await process_acceptances(bot, st)
        assert order.status == 'payout_pending' and len(st.executor_payouts) == 1
        assert st.executor_payouts[0]['amount_kopecks'] is None
        await process_acceptances(bot, st)
        assert len(storage.MemoryStore().executor_payouts) == 1
        second = storage.OrderDraft(id='second', application_id='app', customer_telegram_id=1, executor_telegram_id=3, status='delivered', customer_accepted_at=datetime.now(timezone.utc).isoformat())
        st.orders[second.id] = second
        assert st.terminalize_order('second', status='closed')[0]
        assert st.terminalize_order('second', status='closed')[0] is None
        assert len(st.executor_payouts) == 2
    print('OK: notice retry, approval, deadline and idempotent accrual')

if __name__ == '__main__': asyncio.run(main())
