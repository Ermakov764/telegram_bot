from types import SimpleNamespace
from unittest.mock import Mock

from bot.domain_models import ApplicationDraft
from bot.handlers import customer
from bot.config import settings


def test_payment_buttons_open_matching_miniapp(monkeypatch):
    first = ApplicationDraft(id="first-app", customer_telegram_id=1, customer_number="2345",
                             work_type_name="Курсовая", status="awaiting_payment", price_rub=10000)
    second = ApplicationDraft(id="second-app", customer_telegram_id=1, customer_number="107",
                              work_type_name="Практика", status="payment_reported", price_rub=2000)
    monkeypatch.setattr(customer, "store", SimpleNamespace(
        customer_applications=lambda uid: [first, second],
        has_open_payment_verify=lambda app_id: app_id == second.id, save=Mock(),
    ))
    monkeypatch.setattr("bot.quote_backfill.backfill_quote_fields", lambda app, st: False)
    monkeypatch.setattr(settings, "webapp_public_url", "https://example.test")
    text, keyboard = customer.customer_payments_page(1)
    assert text == "<b>Платежи · 2</b>"
    buttons = {row[0].text: row[0] for row in keyboard.inline_keyboard}
    assert buttons["№2345 · Курсовая · 10 000 ₽"].web_app.url.endswith("?app=first-app")
    assert buttons["№107 · Практика · Чек на проверке"].web_app.url.endswith("?app=second-app")
    assert buttons["На главную"].callback_data == "cust:home"


def test_empty_payments_have_home_navigation(monkeypatch):
    monkeypatch.setattr(customer, "store", SimpleNamespace(customer_applications=lambda uid: []))
    text, keyboard = customer.customer_payments_page(1)
    assert "Платежи · 0" in text
    assert len(keyboard.inline_keyboard) == 1
