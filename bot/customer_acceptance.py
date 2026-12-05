"""Приёмка результата заказчиком и закрытие по окончании срока правок."""
from datetime import datetime, timedelta, timezone
import logging

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from bot.storage import store

log = logging.getLogger(__name__)
REVIEW_DAYS = {'lab': 3, 'practice': 3, 'formatting': 3, 'article_rinc': 3,
               'coursework': 7, 'thesis_higher': 10, 'thesis_spo': 10}


def acceptance_keyboard(order):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text='✅ Принять работу', callback_data=f'cust:acceptwork:{order.id[:8]}'),
        InlineKeyboardButton(text='✏️ Нужны правки', callback_data=f'cust:revwork:{order.id[:8]}'),
    ]])


async def send_acceptance_notice(bot, order, st=store):
    if order.status != 'delivered' or not order.review_notice_pending:
        return
    days = REVIEW_DAYS.get(order.work_type_code)
    if days is None:
        log.warning('Unknown review period for order %s', order.id)
        return
    text = (f'📦 Работа по заказу <code>{order.id[:8]}</code> выдана. '
            f'Проверьте её в течение {days} дн. и выберите действие ниже. '
            'Если нужны правки, нажмите кнопку и сообщите менеджеру подробности. '
            'Если ответа не будет, заказ закроется после окончания срока.')
    try:
        await bot.send_message(order.customer_telegram_id, text, reply_markup=acceptance_keyboard(order))
    except Exception:
        log.exception('Acceptance notice failed for order %s', order.id)
        return
    # Повторный запуск таймера после успешной доставки не допускается.
    if order.status == 'delivered' and order.review_notice_pending:
        order.review_deadline_at = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()
        order.review_notice_pending = False
        st.save()


async def notify_close(bot, order):
    from bot.executor_compensation import format_compensation
    amount = order.executor_payout_kopecks
    detail = f"Начислено: {format_compensation(amount)}." if amount is not None else "Сумма начисления требует уточнения."
    for uid, text in [(order.manager_telegram_id, f'✅ Заказ {order.id[:8]} закрыт. {detail}'),
                      (order.executor_telegram_id, f'✅ Заказ {order.id[:8]} закрыт. {detail} Перевод выполняется отдельно.')]:
        if uid:
            try:
                await bot.send_message(uid, text)
            except Exception:
                log.exception('Order close notice failed')


async def process_acceptances(bot, st=store, now=None):
    now = now or datetime.now(timezone.utc)
    for order in list(st.orders.values()):
        if order.status != 'delivered':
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
