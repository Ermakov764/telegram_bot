#!/usr/bin/env python3
import asyncio
import io
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fastapi import UploadFile, HTTPException
from bot import bot_client
import bot.storage as storage
import bot.webapp_api as api
import bot.executor_payout as flow
from bot.webapp_auth import WebAppUser

async def main():
    with tempfile.TemporaryDirectory() as tmp:
        storage.DATA_DIR=Path(tmp); storage.DATA_FILE=Path(tmp)/'store.json'
        st=storage.MemoryStore(); api.store=st; flow.store=st
        order=storage.OrderDraft(id='order', application_id='app', customer_telegram_id=1, manager_telegram_id=2, executor_telegram_id=3, status='payout_pending')
        st.orders[order.id]=order
        payout={'order_id':'order','executor_id':3,'status':'requisites_confirmed','requisites':'СБП','requisites_version':'v1','amount_kopecks':90000}
        st.executor_payouts.append(payout)
        class Bot:
            async def send_document(self, *a, **k): return SimpleNamespace(document=SimpleNamespace(file_id='fid'))
        async def with_bot(fn): return await fn(Bot())
        bot_client.with_bot=with_bot
        manager=WebAppUser(2, None)
        class File:
            filename = 'receipt.pdf'
            async def read(self): return b'pdf'
        result=await api.upload_payout_receipt('order', File(), manager)
        assert order.status == 'payout_pending' and payout['receipt_draft']['version'] == result['version']
        try: await api.confirm_executor_payout('order', api.PayoutConfirmIn(version='stale'), manager)
        except HTTPException as e: assert e.status_code == 409
        else: raise AssertionError('stale version accepted')
        try: await api.confirm_executor_payout('order', api.PayoutConfirmIn(version=result['version']), WebAppUser(4,None))
        except HTTPException as e: assert e.status_code == 403
        else: raise AssertionError('unauthorized user accepted')
        payout['requisites_version']='v2'
        try: await api.confirm_executor_payout('order', api.PayoutConfirmIn(version=result['version']), manager)
        except HTTPException as e: assert e.status_code == 409
        else: raise AssertionError('changed requisites accepted')
        payout['requisites_version']='v1'
        await api.confirm_executor_payout('order', api.PayoutConfirmIn(version=result['version']), manager)
        assert order.status == 'closed' and payout['status'] == 'paid'
    print('OK: panel receipt staging, authorization and confirmation')
if __name__ == '__main__': asyncio.run(asyncio.wait_for(main(), timeout=8))
