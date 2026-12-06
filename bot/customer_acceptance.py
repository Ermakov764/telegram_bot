"""Приёмка результата заказчиком и закрытие по окончании срока правок."""
from datetime import datetime, timedelta, timezone
import logging

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from bot.storage import store
from uuid import uuid4

log = logging.getLogger(__name__)
REVIEW_DAYS = {'lab': 3, 'practice': 3, 'formatting': 3, 'article_rinc': 3,
               'coursework': 7, 'thesis_higher': 10, 'thesis_spo': 10,
               'article_vak3': 7, 'article_vak2': 10, 'article_vak1': 10}


def ensure_delivery_token(order, st=store):
    if not order.review_delivery_token:
        order.review_delivery_token = uuid4().hex[:8]
        st.save()
    return order.review_delivery_token


def acceptance_keyboard(order, st=store):
    token = ensure_delivery_token(order, st)
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='✅ Принять работу', callback_data=f'cust:acceptwork:{order.id[:8]}:{token}')],
        [InlineKeyboardButton(text='✏️ Отправить на доработку', callback_data=f'cust:revwork:{order.id[:8]}:{token}')],
    ])


async def send_acceptance_notice(bot, order, st=store):
    if order.status != 'delivered' or not order.review_notice_pending:
        return
    days = REVIEW_DAYS.get(order.work_type_code)
    if days is None:
        log.warning('Unknown review period for order %s', order.id)
        return
    text = (f'📦 <b>Работа готова — проверьте результат</b>\n'
            f'Заказ <code>{order.id[:8]}</code>\n\n'
            'Файлы находятся выше в переписке. Проверьте их и выберите действие:\n'
            '✅ <b>Принять работу</b>, если всё готово;\n'
            '✏️ <b>Отправить на доработку</b>, если нужны исправления.\n\n'
            f'Срок проверки — {days} дн. Если ответа не будет, после окончания срока начнётся расчёт с исполнителем.')
    try:
        await bot.send_message(order.customer_telegram_id, text, reply_markup=acceptance_keyboard(order, st))
    except Exception:
        log.exception('Acceptance notice failed for order %s', order.id)
        return
    # Повторный запуск таймера после успешной доставки не допускается.
    if order.status == 'delivered' and order.review_notice_pending:
        order.review_deadline_at = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()
        order.review_notice_pending = False
        st.save()


async def notify_close(bot, order):
    if order.status == 'payout_pending':
        from bot.executor_payout import notify_payout_started
        await notify_payout_started(bot, order)
    else:
        try:
            await bot.send_message(order.customer_telegram_id, f'✅ Заказ {order.id[:8]} завершён.')
        except Exception:
            log.exception('Order close notice failed')


async def process_acceptances(bot, st=store, now=None):
    now = now or datetime.now(timezone.utc)
    for order in list(st.orders.values()):
        if order.status != 'delivered' or any(d.get('status') == 'open' for d in order.disputes):
            continue
        if order.review_notice_pending:
            await send_acceptance_notice(bot, order, st)
        if not order.review_deadline_at:
            continue
        try:
            due = datetime.fromisoformat(order.review_deadline_at) <= now
        except (ValueError, TypeError):
            continue
        if due:
            updated, _ = st.terminalize_order(order.id, status='closed')
            if updated:
                await notify_close(bot, updated)
