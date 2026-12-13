"""Domain modules work independently and payout views scan the ledger once."""
import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot.domain_models import ApplicationDraft, OrderDraft
from bot.payout_view import payments_payload
from bot.payout_service import ensure_statement

assert 'bot.webapp_api' not in sys.modules


class CountingRows(list):
    def __iter__(self):
        self.scans += 1
        return super().__iter__()


def test_payout_view():
    ledger = CountingRows()
    ledger.scans = 0
    st = SimpleNamespace(orders={}, applications={}, executor_payouts=ledger)
    for index in range(50):
        identifier = str(index)
        app = ApplicationDraft(id=identifier, customer_telegram_id=1)
        app.manager_panel['settlement_per_stage'] = True
        app.payment_stages = [{'executor_fee_kopecks': 100}, {'executor_fee_kopecks': 200}]
        st.applications[identifier] = app
        st.orders[identifier] = OrderDraft(id=identifier, application_id=identifier,
            customer_telegram_id=1, executor_telegram_id=3, status='in_progress')
        ledger.append({'id':identifier, 'order_id':identifier, 'executor_id':3,
                       'stage':0, 'amount_kopecks':100, 'status':'paid'})
    result = payments_payload(st, 3)
    assert result['totals'] == {'expected':10000, 'pending':0, 'paid':5000}
    assert len(result['payouts']) == 100
    assert ledger.scans == 1
    assert payments_payload(st, 4)['payouts'] == []
    payout = {'amount_kopecks': 5000}
    statement = ensure_statement(payout)
    assert ensure_statement(payout) is statement
    assert statement['total_kopecks'] == 5000


async def test_transport_cleanup():
    from bot.bot_client import with_bot
    from bot.config import settings
    bot = SimpleNamespace(session=SimpleNamespace(close=AsyncMock()))
    with patch('bot.bot_client.make_bot', return_value=bot), patch.object(settings, 'bot_token', 'test'):
        async def succeed(client):
            assert client is bot
            return 'result'
        assert await with_bot(succeed) == 'result'
        async def fail(client):
            raise RuntimeError('test')
        try:
            await with_bot(fail)
        except RuntimeError:
            pass
        else:
            raise AssertionError('Transport must preserve operation failures')
        assert bot.session.close.await_count == 2


def test_auth_and_migrations():
    from starlette.requests import Request
    from bot import storage
    from bot.config import settings
    from bot.webapp_auth import init_data_from_request

    def request(headers=(), query=b''):
        return Request({'type': 'http', 'headers': list(headers), 'query_string': query})

    headers = [(b'authorization', b'tma signed'), (b'x-telegram-init-data', b'other')]
    assert init_data_from_request(request(headers)) == 'signed'
    with patch.object(settings, 'webapp_production', True):
        assert init_data_from_request(request(query=b'tgWebAppData=query')) is None
    with patch.object(settings, 'webapp_production', False):
        assert init_data_from_request(request(query=b'tgWebAppData=query')) == 'query'
    assert storage.ApplicationDraft is ApplicationDraft
    assert storage.OrderDraft is OrderDraft
    names = [
        '_migrate_work_tasks', '_migrate_payment_verify_receipts',
        '_migrate_orders_from_applications', '_migrate_order_managers',
        '_migrate_executor_acceptance', '_migrate_quote_payment_fields',
        '_migrate_payment_schedules', '_migrate_public_ids', '_hydrate_owner_events',
    ]
    calls = []
    st = storage.MemoryStore.__new__(storage.MemoryStore)
    for name in names:
        setattr(st, name, lambda name=name: calls.append(name))
    st._migrate_loaded_state()
    assert calls == names


def test_catalog_lookup():
    from fastapi import HTTPException
    from bot import manager_finance_service as finance

    catalog = {
        'first': {'submission_id': 'submission', 'index': 1},
        'duplicate': {'submission_id': 'submission', 'index': 1},
        'second': {'submission_id': 'submission', 'index': 2},
        'foreign': {'submission_id': 'other', 'index': 3},
    }
    with patch.object(finance.panel, 'file_catalog', return_value=catalog):
        assert finance.catalog_ids_for_submission_indices(
            None, None, {'id': 'submission'}, [2, 1, 2]
        ) == ['second', 'first', 'second']
        try:
            finance.catalog_ids_for_submission_indices(None, None, {'id': 'submission'}, [3])
        except HTTPException as error:
            assert error.status_code == 404
        else:
            raise AssertionError('Files from another submission must be rejected')


if __name__ == '__main__':
    test_payout_view()
    test_auth_and_migrations()
    test_catalog_lookup()
    asyncio.run(test_transport_cleanup())
    print('PASS independent domain modules, linear payout lookup and transport cleanup')
