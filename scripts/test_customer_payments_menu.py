"""Payment menu ownership, pagination and persistent payment cards."""
import asyncio
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot import storage
from bot.config import settings
from bot.handlers import customer
from bot.customer_payment_webapp import customer_quote_notify_kb, upsert_customer_payment_notice


async def main():
    with tempfile.TemporaryDirectory() as directory:
        with patch.object(storage, 'DATA_DIR', Path(directory)), patch.object(storage, 'DATA_FILE', Path(directory) / 'store.json'):
            store = storage.MemoryStore()
            for i in range(10):
                app = store.create_application(1)
                app.topic = f'Work {i}'
                app.status = 'awaiting_payment'
                app.price_rub = 1000
            foreign = store.create_application(2)
            foreign.topic = 'Private foreign application'
            foreign.status = 'awaiting_payment'
            with patch.object(customer, 'store', store), patch.object(settings, 'webapp_public_url', 'https://example.test'):
                app.status = 'quote_sent'
                app.quote_acceptance_required = True
                app.payment_requisites = 'Bank details'
                text, keyboard = customer.customer_payments_page(1)
                assert app.status == 'awaiting_payment'
                assert not app.quote_acceptance_required
                _, error = store.accept_quote(app.id, 1)
                assert 'больше не требуется' in error
                updated = store.set_quoted(app.id, 1000, payment_requisites='Bank details', require_acceptance=True)
                assert updated.status == 'awaiting_payment'
                assert not updated.quote_acceptance_required
                assert foreign.topic not in text
                links = [button for row in keyboard.inline_keyboard for button in row if button.web_app]
                assert len(links) == 8
                assert all('/customer/payment?app=' in button.web_app.url for button in links)
                _, second = customer.customer_payments_page(1, 1)
                assert len([b for row in second.inline_keyboard for b in row if b.web_app]) == 2
                assert customer_quote_notify_kb(app.id, accept_quote=True).inline_keyboard[0][0].web_app
                bot = SimpleNamespace(send_message=AsyncMock(return_value=SimpleNamespace(message_id=55)), edit_message_text=AsyncMock())
                await upsert_customer_payment_notice(bot, app, 'Payment due')
                await upsert_customer_payment_notice(bot, app, 'Under review')
                await upsert_customer_payment_notice(bot, app, 'Confirmed')
                assert bot.send_message.await_count == 1
                assert bot.edit_message_text.await_count == 2
                assert app.manager_panel['customer_payment_notice_mid'] == 55
    print('PASS: payment menu ownership, pagination, Mini App buttons and updated payment status card')


asyncio.run(main())
