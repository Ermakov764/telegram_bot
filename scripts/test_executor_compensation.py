#!/usr/bin/env python3
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot.storage as storage
from bot.executor_compensation import compensation_kopecks, format_compensation
from bot.executor_offers import offer_format

with tempfile.TemporaryDirectory() as tmp:
    storage.DATA_DIR = Path(tmp)
    storage.DATA_FILE = Path(tmp) / 'store.json'
    st = storage.MemoryStore()
    app = storage.ApplicationDraft(id='app', customer_telegram_id=1, price_rub=1001)
    st.applications['app'] = app
    order = st._create_order_from_application(app)
    assert order.executor_payout_kopecks == 30030
    assert compensation_kopecks(3000) == 90000
    assert format_compensation(30030) == '300,30 ₽'
    assert '300,30 ₽' in offer_format(order, app, {})
    app.price_rub = 9000
    order.executor_telegram_id = 3
    order.status = 'delivered'
    order.customer_accepted_at = storage.utc_now_iso()
    assert st.terminalize_order(order.id, status='closed')[0]
    assert st.executor_payouts[0]['amount_kopecks'] == 30030
    assert storage.MemoryStore().executor_payouts[0]['status'] == 'pending'
print('OK: 30 percent snapshot, offer and accrual')
