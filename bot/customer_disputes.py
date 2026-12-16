"""Спор заказчика приостанавливает выдачу и выплату по заказу."""
import logging
from uuid import uuid4
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from bot.storage import store, utc_now_iso
from bot.formatting import escape_html
from bot.queued_bot import access_context

router = Router(name='customer_disputes')
log = logging.getLogger(__name__)

class DisputeFlow(StatesGroup):
    reason = State()

@router.callback_query(F.data.startswith('dispute:open:'))
async def open_dispute(callback: CallbackQuery, state: FSMContext):
    order = store.find_order_by_id_prefix((callback.data or '').split(':')[-1])
    uid = callback.from_user.id
    if store.get_role(uid) != 'customer' or not order or order.customer_telegram_id != uid or order.status in store._TERMINAL_ORDER_STATUSES:
        return await callback.answer('Спор недоступен', show_alert=True)
    if any(d.get('status') == 'open' for d in order.disputes):
        return await callback.answer('Спор по заказу уже открыт', show_alert=True)
    await state.set_state(DisputeFlow.reason); await state.update_data(dispute_order=order.id)
    await callback.answer()
    await callback.message.answer('Опишите спор или жалобу одним сообщением. Для отмены используйте /cancel.')

@router.message(DisputeFlow.reason, F.text, ~F.text.startswith("/"))
async def dispute_reason(message: Message, state: FSMContext):
    uid = message.from_user.id
    order = store.orders.get((await state.get_data()).get('dispute_order'))
    if store.get_role(uid) != 'customer' or not order or order.customer_telegram_id != uid or order.status in store._TERMINAL_ORDER_STATUSES:
        await state.clear(); return await message.answer('Спор недоступен.')
    if any(d.get('status') == 'open' for d in order.disputes):
        await state.clear(); return await message.answer('Спор уже открыт.')
    reason = (message.text or '').strip()
    if len(reason) < 5: return await message.answer('Опишите проблему подробнее: не менее 5 символов.')
    dispute = {'id': uuid4().hex, 'status': 'open', 'reason': reason[:2000], 'opened_at': utc_now_iso(), 'manager_notice_pending': bool(order.manager_telegram_id)}
    order.disputes.append(dispute); store.save(); await state.clear()
    await message.answer('⚠️ Спор открыт. Менеджер рассмотрит обращение; выдача результата и выплата исполнителю приостановлены.')
    await notify_disputes(message.bot)

async def notify_disputes(bot):
    for order in list(store.orders.values()):
        for d in order.disputes:
            if not d.get('manager_notice_pending') or not order.manager_telegram_id: continue
            try:
                await bot.send_message(
                    order.manager_telegram_id,
                    f'⚠️ Заказчик открыл спор по заказу <code>{order.id[:8]}</code>:\n{escape_html(d.get("reason", "")[:800])}\nОткройте заказ в панели.',
                    **access_context(bot, application_id=order.application_id, order_id=order.id,
                                     required_role="manager"),
                )
                d['manager_notice_pending'] = False; store.save()
            except Exception: log.exception('Dispute notification failed')

def resolve_dispute(order, dispute, manager_id, decision):
    """Compatibility entry point for callers using this module's store."""
    from bot.dispute_service import resolve_dispute as resolve

    return resolve(store, order, dispute, manager_id, decision)


async def notify_dispute_resolutions(bot):
    for order in list(store.orders.values()):
        for d in order.disputes:
            if not d.get('customer_notice_pending'): continue
            try:
                await bot.send_message(
                    order.customer_telegram_id,
                    f'✅ Спор по заказу <code>{order.id[:8]}</code> рассмотрен менеджером.\nРешение: {escape_html(d.get("decision", "")[:1000])}',
                    **access_context(bot, application_id=order.application_id, order_id=order.id),
                )
                d['customer_notice_pending'] = False; store.save()
            except Exception: log.exception('Dispute resolution notification failed')
