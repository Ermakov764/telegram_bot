"""Mini App оплаты заказчика: URL и кнопки."""

from __future__ import annotations

from urllib.parse import quote

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from bot.config import settings


def customer_payment_public_base() -> str | None:
    pub = (settings.webapp_public_url or "").strip().rstrip("/")
    return pub or None


def customer_payment_url(application_id: str) -> str | None:
    base = customer_payment_public_base()
    if not base:
        return None
    app_q = quote(application_id, safe="")
    return f"{base}/customer/payment?app={app_q}"


def customer_payment_webapp_button(application_id: str) -> InlineKeyboardButton | None:
    url = customer_payment_url(application_id)
    if not url:
        return None
    return InlineKeyboardButton(text="💳 Оплатить", web_app=WebAppInfo(url=url))


def customer_quote_notify_kb(application_id: str) -> InlineKeyboardMarkup:
    p = application_id[:8]
    rows: list[list[InlineKeyboardButton]] = []
    pay = customer_payment_webapp_button(application_id)
    if pay:
        rows.append([pay])
    rows.extend(
        [
            [InlineKeyboardButton(text="📂 Открыть заявку", callback_data=f"cust:open:{p}")],
            [
                InlineKeyboardButton(
                    text="📜 Переписка", callback_data=f"cust:hist:{p}:0"
                ),
                InlineKeyboardButton(
                    text="📋 Мои заявки", callback_data="cust:list:active:0"
                ),
            ],
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def customer_quote_message_html(
    topic: str, price_rub: int, parts_note: str = ""
) -> str:
    from bot.formatting import escape_html

    if customer_payment_public_base():
        tail = "Откройте экран <b>💳 Оплатить</b>: реквизиты, чек и отправка на проверку."
    else:
        tail = (
            "После перевода нажмите «Я оплатил — приложить чек» в карточке заявки."
        )
    return (
        f"Цена по «{escape_html(topic[:120])}»:\n"
        f"<b>{price_rub} ₽</b>{parts_note}\n"
        f"{tail}"
    )