#!/usr/bin/env python3
import asyncio
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot.storage as storage
import bot.handlers.executor as executor
import bot.webapp_api as api
from bot.executor_notify import retry_work_notifications
from bot.webapp_auth import WebAppUser
from fastapi import HTTPException

async def main():
    with tempfile.TemporaryDirectory() as tmp:
        storage.DATA_DIR=Path(tmp); storage.DATA_FILE=Path(tmp)/'store.json'
        st=storage.MemoryStore(); api.store=st; executor.store=st
        app=storage.ApplicationDraft(id='app', customer_telegram_id=1, status='in_progress')
        order=storage.OrderDraft(id='order', application_id='app', customer_telegram_id=1, manager_telegram_id=2, executor_telegram_id=3, status='in_progress')
        st.applications['app']=app; st.orders['order']=order; st.roles[3]='executor'
        files=[{'file_id':'f1','name':'one.pdf'}, {'file_id':'f2','name':'two.pdf'}]
        preview, _ = executor._submission_preview({'submission_order':'order','submission_files':files,'submission_comment':'готово'})
        assert 'one.pdf' in preview and 'two.pdf' in preview and 'готово' in preview
        before=executor._draft_token({'submission_order':'order','submission_files':files})
        assert before != executor._draft_token({'submission_order':'order','submission_files':files[:1]})
        row, error=st.submit_executor_work('order',3,files,'готово'); assert row and row['manager_notice_pending']
        class Bot:
            fail=True
            sent=[]
            async def send_message(self, uid, text, **kw):
                if self.fail: raise RuntimeError('offline')
                self.sent.append((uid,text))
        bot=Bot(); await retry_work_notifications(bot,data_store=st)
        assert storage.MemoryStore().work_submissions[0]['manager_notice_pending']
        bot.fail=False; await retry_work_notifications(bot,data_store=st); await retry_work_notifications(bot,data_store=st)
        assert len(bot.sent)==1 and 'one.pdf' in bot.sent[0][1]
        st.manager_may_act_on_order=lambda oid, mid: (mid==2, 'denied')
        reviewed, error=st.review_executor_work('order',2,'accept','принято'); assert reviewed and reviewed['executor_review_notice_pending']
        await retry_work_notifications(bot,data_store=st); assert bot.sent[-1][0]==3
        async def with_bot(fn): return await fn(bot)
        api._with_bot=with_bot
        async def download(bot, fid): return b'data', 'application/pdf', fid+'.pdf'
        api.download_telegram_file=download
        delivered=[]
        async def deliver(bot, **kw): delivered.append(kw['filename']); return True, True
        api.deliver_attachment_to_customer=deliver
        body=api.WorkDeliveryIn(submission_id=row['id'],indices=[0,1]); manager=WebAppUser(2,None)
        try: await api.deliver_work_files('order',body,WebAppUser(4,None))
        except HTTPException as e: assert e.status_code==403
        else: raise AssertionError('unauthorized delivery')
        result=await api.deliver_work_files('order',body,manager); assert result['sent']==[0,1]
        result=await api.deliver_work_files('order',body,manager); assert result['already_sent']==[0,1] and len(delivered)==2
    print('OK: draft preview, retry notices, authorization and file delivery')
if __name__=='__main__': asyncio.run(main())
