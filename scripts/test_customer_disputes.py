#!/usr/bin/env python3
import asyncio
import sys
import tempfile
from pathlib import Path
from datetime import datetime, timedelta, timezone
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
import bot.storage as storage
import bot.customer_disputes as disputes
import bot.webapp_api as api
import bot.manager_chat as manager_chat
from bot.manager_panel_work import dispute_resolve
from bot.webapp_auth import WebAppUser
from fastapi import HTTPException

async def main():
    with tempfile.TemporaryDirectory() as tmp:
        storage.DATA_DIR=Path(tmp); storage.DATA_FILE=Path(tmp)/'store.json'
        st=storage.MemoryStore(); api.store=st; disputes.store=st
        now=datetime.now(timezone.utc)
        order=storage.OrderDraft(id='order',application_id='app',customer_telegram_id=1,manager_telegram_id=2,executor_telegram_id=3,status='delivered',review_deadline_at=(now-timedelta(hours=1)).isoformat())
        d={'id':'d','status':'open','reason':'Проблема','opened_at':(now-timedelta(hours=2)).isoformat()}; order.disputes=[d]; st.orders[order.id]=order
        assert st.terminalize_order('order',status='closed')[0] is None
        original_store = storage.store
        storage.store = st
        class Bot:
            async def send_media_group(self,*args,**kwargs): raise AssertionError('group delivery bypassed hold')
            async def send_document(self,*args,**kwargs): raise AssertionError('file delivery bypassed hold')
        bot=Bot()
        assert await manager_chat.deliver_attachment_to_customer(bot,application_id='app',customer_id=1,manager_id=2,file_bytes=b'f',filename='f.pdf',mime='application/pdf') == (False,False)
        assert await manager_chat.deliver_attachments_batch(bot,application_id='app',customer_id=1,manager_id=2,items=[(b'a','a.pdf','application/pdf'),(b'b','b.pdf','application/pdf')]) == (False,False)
        storage.store = original_store
        try: await api.resolve_customer_dispute('order','d',api.DisputeResolveIn(decision='Решение'),WebAppUser(4,None))
        except HTTPException as e: assert e.status_code==403
        else: raise AssertionError('unauthorized')
        await dispute_resolve(st, storage.ApplicationDraft(id='app', customer_telegram_id=1), WebAppUser(2, None), {'disputeId': 'd', 'decision': 'Исправляем работу'})
        assert d['decision'] == 'Исправляем работу'
        assert d['status'] == 'resolved'
        assert datetime.fromisoformat(order.review_deadline_at)>now
        assert not disputes.resolve_dispute(order,d,2,'Повтор')
        order.status='payout_pending'; order.disputes.append({'status':'open'})
        st.executor_payouts.append({'order_id':'order','status':'requisites_confirmed','receipt':{'file_id':'f'}})
        assert st.complete_executor_payout('order',2)[0] is None
    print('OK: dispute blocks close and payout, authorizes resolution and pauses deadline')
if __name__=='__main__': asyncio.run(main())
