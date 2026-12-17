from types import SimpleNamespace
from unittest.mock import Mock

from bot.customer_feed import feed_card
from bot.domain_models import ApplicationDraft, OrderDraft


def fixture():
    app = ApplicationDraft(id='application', customer_telegram_id=1, topic='<Тема>', status='awaiting_price')
    st = SimpleNamespace(order_for_application=Mock(return_value=None),
                         conversation_for_application=Mock(return_value=[]),
                         has_open_payment_verify=Mock(return_value=False),
                         application_claimed_by=Mock(return_value=2), manager_inbox=[])
    return app, st


def test_read_message_remains_until_reply():
    app, st = fixture()
    st.conversation_for_application.return_value = [{'who': 'manager', 'label': 'менеджер', 'text': '<Вопрос>'}]
    text, keyboard = feed_card(st, app)
    assert '&lt;Вопрос&gt;' in text
    assert keyboard.inline_keyboard[-1][0].text == 'Ответить'
    app.customer_unread_manager = 0
    assert feed_card(st, app)
    st.conversation_for_application.return_value.append({'who': 'client', 'text': 'Да'})
    assert feed_card(st, app) is None


def test_payment_disappears_during_verification():
    app, st = fixture()
    app.status = 'awaiting_payment'
    app.price_rub = 10000
    app.payment_requisites = 'Bank'
    text, keyboard = feed_card(st, app)
    assert '10 000 ₽' in text
    assert keyboard.inline_keyboard[0][0].text == 'Оплатить'
    st.has_open_payment_verify.return_value = True
    assert feed_card(st, app) is None


def test_closed_order_has_no_actions():
    app, st = fixture()
    st.order_for_application.return_value = OrderDraft(id='order', application_id=app.id,
                                                       customer_telegram_id=1, status='closed')
    st.conversation_for_application.return_value = [{'who': 'manager', 'text': 'Done'}]
    assert feed_card(st, app) is None
