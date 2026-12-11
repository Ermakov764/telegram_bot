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
    return InlineKeyboardButton(text="📱 Экран оплаты", web_app=WebAppInfo(url=url))


def customer_quote_notify_kb(
    application_id: str, *, accept_quote: bool = False
) -> InlineKeyboardMarkup:
    p = application_id[:8]
    rows: list[list[InlineKeyboardButton]] = []
    if accept_quote:
        rows.append(
            [InlineKeyboardButton(text="✅ Принять цену", callback_data=f"cust:quote:ok:{p}")]
        )
    rows.append([InlineKeyboardButton(text="💳 Оплатить", callback_data=f"cust:pay:req:{p}")])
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


async def notify_customer_payment_rejected(
    bot,
    app,
    *,
    note: str = "",
    manager_id: int | None = None,
    form_resent: bool = True,
) -> None:
    from bot.formatting import escape_html
    from bot.customer_notify import notify_customer_manager_reply

    body = (note or app.payment_reject_note or "").strip()
    if not body:
        body = "Оплата не подтверждена. Проверьте реквизиты и приложите чек снова."
    topic = escape_html((app.topic or "—")[:120])
    price = app.amount_due()
    req = (app.payment_requisites or "").strip()
    price_line = ""
    if price and price > 0 and req and form_resent:
        price_line = (
            f"\n<b>К оплате: {price} ₽</b> (реквизиты — в экране «Оплатить»).\n"
        )
    elif not form_resent:
        price_line = "\nМенеджер вышлет сумму и реквизиты отдельно.\n"
    text = (
        f"❌ <b>Оплата не подтверждена</b>\n"
        f"Заявка <code>{escape_html(app.customer_number or app.id[:8])}</code> · {topic}\n\n"
        f"{escape_html(body)}"
        f"{price_line}\n"
        "Нажмите <b>💳 Оплатить</b> и отправьте новый чек."
    )
    kb = customer_quote_notify_kb(app.id)
    if customer_payment_public_base():
        try:
            await bot.send_message(app.customer_telegram_id, text, reply_markup=kb)
            return
        except Exception:
            pass
    await notify_customer_manager_reply(
        bot,
        app,
        kind="quote" if form_resent and price and req else "message",
        hint=body[:120],
        manager_id=manager_id,
    )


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
        f"<b>{price_rub} ₽</b>{escape_html(parts_note)}\n"
        f"{tail}"
    )
