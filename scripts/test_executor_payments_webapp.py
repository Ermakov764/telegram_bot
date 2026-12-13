"""Payout ownership, stage totals, acknowledgements and receipt access."""
import asyncio
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch, AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi import FastAPI
from httpx import AsyncClient, ASGITransport
from bot import storage
from bot import executor_payments_webapp as payments
from bot.webapp_auth import WebAppUser


async def main():
    with tempfile.TemporaryDirectory() as directory:
        with patch.object(storage, 'DATA_DIR', Path(directory)), patch.object(storage, 'DATA_FILE', Path(directory) / 'store.json'):
            st = storage.MemoryStore()
            app = st.create_application(1)
            app.manager_panel['settlement_per_stage'] = True
            app.payment_stages = [{'title': 'Первая часть', 'executor_fee_kopecks': 10000},
                                  {'executor_fee_kopecks': 20000}, {'executor_fee_kopecks': 30000}]
            order = storage.OrderDraft(id='own', application_id=app.id, customer_telegram_id=1,
                executor_telegram_id=3, manager_telegram_id=2, status='in_progress', topic='Курсовая')
            foreign = storage.OrderDraft(id='foreign', application_id='other', customer_telegram_id=1, executor_telegram_id=4)
            st.orders.update(own=order, foreign=foreign)
            st.executor_payouts.extend([
                {'id': 'paid', 'order_id':'own', 'executor_id':3, 'stage':0, 'amount_kopecks':10000,
                 'status':'paid', 'receipt':{'file_id':'ufs:receipt'}},
                {'id':'pending', 'order_id':'own', 'executor_id':3, 'stage':1, 'amount_kopecks':20000,'status':'pending'},
                {'id':'foreign', 'order_id':'foreign','executor_id':4,'amount_kopecks':99999,'status':'paid'},
            ])
            api = FastAPI()
            api.include_router(payments.router)
            api.dependency_overrides[payments.executor_user] = lambda: WebAppUser(3, None)
            with patch.object(payments, 'store', st):
                async with AsyncClient(transport=ASGITransport(app=api), base_url='http://test') as client:
                    response = await client.get('/api/executor/payments')
                    result = response.json()
                    assert result['totals'] == {'expected':30000,'pending':20000,'paid':10000}, result
                    assert len(result['payouts']) == 3
                    for action in ('received', 'missing'):
                        assert (await client.post('/api/executor/payments/foreign/feedback',json={'action':action})).status_code == 404
                        assert (await client.post('/api/executor/payments/pending/feedback',json={'action':action})).status_code == 409
                    assert (await client.get('/api/executor/payments/foreign/receipt')).status_code == 404
                    assert (await client.get('/api/executor/payments/pending/receipt')).status_code == 404
                    for _ in range(2):
                        assert (await client.post('/api/executor/payments/paid/feedback',json={'action':'missing','text':'Проверил счёт'})).status_code == 200
                    assert len(st.executor_messages) == 1
                    for _ in range(2):
                        result = await client.post('/api/executor/payments/paid/feedback',json={'action':'received'})
                        assert result.status_code == 200
                    assert len(st.executor_messages) == 2
                    assert result.json()['label'] == 'Получение подтверждено'
                    assert (await client.post('/api/executor/payments/paid/feedback',json={'action':'missing'})).status_code == 409
                    assert storage.MemoryStore().executor_payouts[0]['received_at']
                    with patch('bot.file_service_client.fetch_original', return_value=(b'%PDF-test','application/octet-stream')):
                        receipt = await client.get('/api/executor/payments/paid/receipt')
                        assert receipt.content == b'%PDF-test'
                        assert receipt.headers['content-type'] == 'application/pdf'
                    with patch('bot.file_service_client.fetch_original', return_value=(b'\x89PNG\r\n\x1a\n', 'application/octet-stream')):
                        receipt = await client.get('/api/executor/payments/paid/receipt')
                        assert receipt.headers['content-type'] == 'image/png'
                    assert (await client.post('/api/executor/payments/orders/foreign/message',json={'text':'test'})).status_code == 404
                    assert (await client.post('/api/executor/payments/orders/own/message',json={'text':'Вопрос'})).status_code == 200
                    st.executor_payouts[0]['receipt'] = {'file_id': 'telegram-file'}
                    with patch('bot.webapp_api._with_bot', new=AsyncMock(side_effect=TimeoutError)):
                        failed = await client.get('/api/executor/payments/paid/receipt')
                        assert failed.status_code == 504
                        assert 'Telegram временно не отвечает' in failed.json()['detail']
                    api.dependency_overrides.clear()
                    assert (await client.get('/api/executor/payments')).status_code == 401
    print('PASS executor payouts: ownership, stage totals, idempotency, persistence, receipts and messages')

if __name__ == '__main__':
    asyncio.run(main())
