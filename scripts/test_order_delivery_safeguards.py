#!/usr/bin/env python3
import asyncio
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot.storage as storage
import bot.handlers.customer as customer
import bot.executor_offers as offers
from bot.executor_notify import retry_revision_notifications
from bot.customer_acceptance import acceptance_keyboard
from bot.config import settings

class Callback:
    def __init__(self, data, bot):
        self.data=data; self.from_user=SimpleNamespace(id=1); self.bot=bot; self.responses=[]
        self.message=SimpleNamespace(answer=self.message_answer)
    async def message_answer(self, *args, **kwargs): pass
    async def answer(self, text='', **kwargs): self.responses.append(text)
class Bot:
    def __init__(self): self.fail=True; self.sent=[]
    async def send_message(self, uid, text, **kwargs):
        if self.fail: raise RuntimeError('offline')
        self.sent.append((uid,text))
    async def send_document(self, uid, file_id):
        if self.fail: raise RuntimeError('offline')
        self.sent.append((uid,file_id))

async def main():
    with tempfile.TemporaryDirectory() as tmp:
        storage.DATA_DIR=Path(tmp); storage.DATA_FILE=Path(tmp)/'store.json'
        settings.executor_telegram_ids = '3'
        settings.manager_telegram_ids = '2'
        st=storage.MemoryStore(); customer.store=st; offers.store=st
        order=storage.OrderDraft(id='order', application_id='app', customer_telegram_id=1, manager_telegram_id=2, executor_telegram_id=3, status='quality_accepted')
        st.orders['order']=order; st.roles={1:'customer',2:'manager',3:'executor'}
        old={'id':'old','order_id':'order','status':'accepted','files':[{'file_id':'old'}],'customer_delivered_indices':[0]}
        current={'id':'new','order_id':'order','status':'accepted','files':[{'file_id':'new'}, {'file_id':'second'}]}
        st.work_submissions.extend([old,current])
        assert st.advance_order('order',action='deliver_accepted')[0] is None
        current['customer_delivered_indices']=[0,1]
        assert st.advance_order('order',action='deliver_accepted')[0]
        old_token=order.review_delivery_token
        assert old_token in acceptance_keyboard(order, st).inline_keyboard[0][0].callback_data
        bot=Bot()
        blocked=Callback(f'cust:revwork:order:{old_token}',bot)
        await customer.customer_request_revision(blocked)
        assert order.status=='delivered' and 'Сначала' in blocked.responses[-1]
        bot.fail=False
        unauthorized=Callback(f'cust:workfile:order:{old_token}:0',bot); unauthorized.from_user=SimpleNamespace(id=9)
        await customer.customer_work_file(unauthorized)
        assert order.review_opened_token is None
        await customer.customer_work_file(Callback(f'cust:workfile:order:{old_token}:0',bot))
        assert order.review_opened_token is None and order.review_opened_slots==[0]
        assert order.review_opened_indices==[0]
        await customer.customer_work_file(Callback(f'cust:workfile:order:{old_token}:1',bot))
        assert order.review_opened_token==old_token
        bot.sent.clear(); bot.fail=True
        await customer.customer_request_revision(Callback(f'cust:revwork:order:{old_token}',bot))
        assert order.status=='in_progress' and len(order.revision_events)==1
        assert order.revision_events[0]['manager_pending'] and order.revision_events[0]['executor_pending']
        st=storage.MemoryStore(); customer.store=st; offers.store=st; order=st.orders['order']
        bot.fail=False; await retry_revision_notifications(bot,data_store=st); await retry_revision_notifications(bot,data_store=st)
        assert [x[0] for x in bot.sent]==[2,3]
        order.status='quality_accepted'; assert st.advance_order('order',action='deliver_accepted')[0]
        assert order.review_delivery_token != old_token
        cb=Callback(f'cust:acceptwork:order:{old_token}',bot); await customer.customer_accept_work(cb)
        assert order.status=='delivered' and cb.responses[-1]=='Приёмка недоступна.'
        legacy=Callback('cust:acceptwork:order',bot); await customer.customer_accept_work(legacy)
        assert order.status=='delivered'
        fresh=Callback(f'cust:acceptwork:order:{order.review_delivery_token}',bot)
        await customer.customer_accept_work(fresh)
        assert order.status=='delivered' and 'Сначала' in fresh.responses[-1]
        await customer.customer_work_file(Callback(f'cust:workfile:order:{order.review_delivery_token}:0',bot))
        await customer.customer_work_file(Callback(f'cust:workfile:order:{order.review_delivery_token}:1',bot))
        # Avoid external delivery from the payout notifier while exercising the callback.
        import bot.customer_acceptance as acceptance
        async def no_notice(*args): pass
        acceptance.notify_close=no_notice
        await customer.customer_accept_work(fresh)
        assert order.status=='payout_pending'
        settings.allow_self_assignment=True
        new=storage.OrderDraft(id='off', application_id='app', customer_telegram_id=1, manager_telegram_id=2, status='awaiting_executor')
        st.orders['off']=new
        offer={'id':'offer','order_id':'off','executor_telegram_id':3,'status':'pending'}; st.executor_offers.append(offer)
        bot.fail=True; await offers.notify_pending_offers(bot,[offer]); assert not offer.get('notified_at')
        bot.fail=False; count=len(bot.sent); await offers.notify_pending_offers(bot,[offer]); await offers.notify_pending_offers(bot,[offer])
        assert offer.get('notified_at') and len(bot.sent)==count+1
    print('OK: delivery gate, stale acceptance, revision and offer retries')
if __name__=='__main__': asyncio.run(main())
