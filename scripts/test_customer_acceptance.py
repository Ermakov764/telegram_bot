#!/usr/bin/env python3
import asyncio
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot.storage as storage
import bot.customer_dialogue as dialogue
import bot.customer_apps_list as apps_list
import bot.menu_kb as menu_kb
from bot.keyboards import customer_app_list_label
from bot.customer_acceptance import send_acceptance_notice, process_acceptances

async def main():
    with tempfile.TemporaryDirectory() as tmp:
        storage.DATA_DIR = Path(tmp)
        storage.DATA_FILE = Path(tmp) / 'store.json'
        st = storage.MemoryStore()
        storage.store = st; dialogue.store = st; apps_list.store = st; menu_kb.store = st
        st.roles[1] = 'customer'
        app = storage.ApplicationDraft(id='app', customer_telegram_id=1, status='in_progress', topic='Тест')
        st.applications['app'] = app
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
        assert 'требуется ваша проверка' in dialogue.customer_application_screen('app')
        buttons = [b for row in dialogue.customer_app_kb('app').inline_keyboard for b in row]
        assert buttons[0].text == '📂 Открыть файлы работы'
        assert not any(b.callback_data.startswith('cust:acceptwork:') for b in buttons)
        order.review_opened_token = order.review_delivery_token
        order.review_opened_indices = [0]
        buttons = [b for row in dialogue.customer_app_kb('app').inline_keyboard for b in row]
        assert [b.text for b in buttons[:3]] == ['📂 Открыть файлы работы', '✅ Принять работу', '✏️ Отправить на доработку']
        assert all(order.review_delivery_token in b.callback_data for b in buttons[:3])
        assert 'проверить работу' in customer_app_list_label(app)
        assert any(button.text == 'Мои заказы · проверить' for row in menu_kb.main_menu_for_user(1).keyboard for button in row)
        order.disputes.append({'status':'open'})
        assert 'открыт спор' in dialogue.customer_application_screen('app')
        assert not any(b.callback_data.startswith(('cust:acceptwork:', 'cust:revwork:')) for row in dialogue.customer_app_kb('app').inline_keyboard for b in row)
        order.disputes.clear()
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
