"""Приёмка результата заказчиком и закрытие по окончании срока правок."""
from datetime import datetime, timedelta, timezone
import logging

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from bot.queued_bot import access_context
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


def all_work_files_opened(order, st=store):
    from bot.manager_delivery_service import customer_delivery_slots, customer_opened_slots

    submissions = st.submissions_for_order(order.id)
    latest = submissions[-1] if submissions else None
    slots = customer_delivery_slots(latest)
    delivered_slots = {row["slot"] for row in slots}
    opened = customer_opened_slots(order)
    return bool(
        order.review_delivery_token
        and order.review_opened_token == order.review_delivery_token
        and delivered_slots
        and delivered_slots.issubset(opened)
    )


def acceptance_keyboard(order, st=store):
    token = ensure_delivery_token(order, st)
    rows = [[InlineKeyboardButton(text='📂 Открыть файлы работы', callback_data=f'cust:work:{order.id[:8]}:{token}')]]
    if not all_work_files_opened(order, st):
        return InlineKeyboardMarkup(inline_keyboard=rows)
    rows.extend([
        [InlineKeyboardButton(text='✅ Принять работу', callback_data=f'cust:acceptwork:{order.id[:8]}:{token}')],
        [InlineKeyboardButton(text='✏️ Отправить на доработку', callback_data=f'cust:revwork:{order.id[:8]}:{token}')],
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def send_acceptance_notice(bot, order, st=store):
    if order.status != 'delivered' or not order.review_notice_pending:
        return
    days = REVIEW_DAYS.get(order.work_type_code)
    if days is None:
        log.warning('Unknown review period for order %s', order.id)
        return
    app = st.applications.get(order.application_id)
    staged = bool(app and app.payment_stages)
    intermediate = bool(staged and app.current_stage < len(app.payment_stages) - 1)
    review_hint = ('После приёмки будет доступна оплата следующей части.' if intermediate else
                   'После приёмки начнётся расчёт с исполнителем.' if staged else
                   f'Срок проверки — {days} дн. Если ответа не будет, после окончания срока начнётся расчёт с исполнителем.')
    text = (f'📦 <b>Работа готова — проверьте результат</b>\n'
            f'Заказ <code>{order.id[:8]}</code>\n\n'
            'Нажмите «Открыть файлы работы», получите и проверьте результат. '
            'После этого можно принять работу или отправить на доработку.\n\n'
            f'{review_hint}')
    try:
        await bot.send_message(
            order.customer_telegram_id, text, reply_markup=acceptance_keyboard(order, st),
            **access_context(bot, application_id=order.application_id, order_id=order.id),
        )
    except Exception:
        log.exception('Acceptance notice failed for order %s', order.id)
        return
    # Повторный запуск таймера после успешной доставки не допускается.
    if order.status == 'delivered' and order.review_notice_pending:
        order.review_deadline_at = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()
        order.review_notice_pending = False
        st.save()
        if st is store and st.get_role(order.customer_telegram_id) == 'customer' and not st.get_customer_active_dialog(order.customer_telegram_id):
            try:
                from bot.reply_menu import refresh_customer_main_menu_keyboard
                await refresh_customer_main_menu_keyboard(bot, order.customer_telegram_id, order.customer_telegram_id, force=True)
            except Exception:
                log.exception('Could not refresh customer menu after delivery')


async def notify_close(bot, order):
    if order.status == 'payout_pending':
        from bot.executor_payout import notify_payout_started
        await notify_payout_started(bot, order)
    else:
        try:
            await bot.send_message(
                order.customer_telegram_id, f'✅ Заказ {order.id[:8]} завершён.',
                **access_context(bot, application_id=order.application_id, order_id=order.id),
            )
        except Exception:
            log.exception('Order close notice failed')


async def notify_next_stage_payment(bot, app, st=store):
    if not app.payment_stages or app.status != 'awaiting_payment' or st.has_open_payment_verify(app.id):
        return
    stage = app.payment_stages[app.current_stage]
    if not stage.get('customer_notice_pending'):
        return
    from bot.customer_payment_webapp import customer_quote_notify_kb, upsert_customer_payment_notice
    try:
        continuation = ("После проверки чека задание получит согласованный исполнитель."
                        if app.manager_panel.get("settlement_per_stage")
                        else "После проверки чека задание получит тот же исполнитель.")
        await upsert_customer_payment_notice(
            bot, app,
            f"Часть принята. Оплатите часть {app.current_stage + 1} из {len(app.payment_stages)} — {stage['amount_rub']} ₽. {continuation}",
            reply_markup=customer_quote_notify_kb(app.id),
        )
    except Exception:
        log.exception('Next stage payment notice failed for application %s', app.id)
        return
    stage['customer_notice_pending'] = False
    st.save()


async def process_acceptances(bot, st=store, now=None):
    now = now or datetime.now(timezone.utc)
    for app in list(st.applications.values()):
        await notify_next_stage_payment(bot, app, st)
    for order in list(st.orders.values()):
        if order.status != 'delivered' or any(d.get('status') == 'open' for d in order.disputes):
            continue
        if order.review_notice_pending:
            await send_acceptance_notice(bot, order, st)
        app = st.applications.get(order.application_id)
        if app and app.payment_stages:
            continue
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
