"""Ручная выплата: подтверждение реквизитов и передача чека."""
import logging
from uuid import uuid4
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message, InlineKeyboardButton, InlineKeyboardMarkup
from bot.storage import store
from bot.formatting import escape_html
from bot.executor_compensation import format_compensation

router = Router(name='executor_payout')
log = logging.getLogger(__name__)

class PayoutFlow(StatesGroup):
    requisites = State()
    receipt = State()


def payout_for(order):
    return next((p for p in store.executor_payouts if p.get('order_id') == order.id), None)


def button(text, data):
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=text, callback_data=data)]])


def get_order(prefix):
    return store.find_order_by_id_prefix(prefix)


async def notify_payout_started(bot, order):
    payout = payout_for(order)
    if not payout or order.status != 'payout_pending': return
    amount = payout.get('amount_kopecks')
    label = format_compensation(amount) if amount is not None else 'сумма требует уточнения'
    if not payout.get('executor_request_notified'):
        try:
            await bot.send_message(order.executor_telegram_id, f'Работа по заказу <code>{order.id[:8]}</code> принята. Начислено: {label}. Укажите реквизиты для перевода.', reply_markup=button('💳 Указать реквизиты', f'payexec:requisites:{order.id[:8]}'))
            payout['executor_request_notified'] = True
            store.save()
        except Exception:
            log.exception('Payout request to executor failed')
    if not payout.get('manager_request_notified'):
        try:
            await bot.send_message(order.manager_telegram_id, f'💳 Заказ <code>{order.id[:8]}</code>: необходимо оплатить исполнителю {label}. Ожидаем подтверждённые реквизиты.', reply_markup=button('💳 Статус выплаты', f'payexec:status:{order.id[:8]}'))
            payout['manager_request_notified'] = True
            store.save()
        except Exception:
            log.exception('Payout notice to manager failed')



@router.callback_query(F.data.startswith('payexec:'))
async def payout_callback(callback: CallbackQuery, state: FSMContext):
    parts = (callback.data or '').split(':')
    if len(parts) < 3: return await callback.answer('Недоступно', show_alert=True)
    action, prefix = parts[1:3]
    order = get_order(prefix)
    payout = payout_for(order) if order else None
    uid = callback.from_user.id
    if not order or order.status != 'payout_pending' or not payout:
        return await callback.answer('Выплата недоступна', show_alert=True)
    if action in ('requisites', 'confirm', 'change'):
        if store.get_role(uid) != 'executor' or order.executor_telegram_id != uid:
            return await callback.answer('Доступно исполнителю заказа', show_alert=True)
        if action in ('confirm', 'change') and (len(parts) != 4 or parts[3] != payout.get('requisites_version') or payout.get('status') != 'requisites_review'):
            return await callback.answer('Реквизиты уже изменены или подтверждены', show_alert=True)
        if action == 'confirm':
            payout['status'] = 'requisites_confirmed'
            store.save()
            await callback.answer('Реквизиты подтверждены')
            await callback.message.answer('✅ Реквизиты подтверждены. Менеджер выполнит перевод.')
            try:
                await callback.bot.send_message(order.manager_telegram_id, f'✅ Исполнитель подтвердил реквизиты по заказу <code>{order.id[:8]}</code>:\n\n{escape_html(payout["requisites"])}\n\nПосле перевода приложите чек.', reply_markup=button('📎 Приложить чек', f'payexec:receipt:{order.id[:8]}'))
            except Exception: log.exception('Confirmed requisites notice failed')
            return
        if payout.get('status') == 'requisites_confirmed':
            return await callback.answer('Реквизиты уже подтверждены. Свяжитесь с менеджером.', show_alert=True)
        await state.set_state(PayoutFlow.requisites)
        await state.update_data(payout_order=order.id)
        await callback.answer()
        return await callback.message.answer('Отправьте реквизиты одним текстовым сообщением. Не отправляйте CVV, PIN или коды подтверждения.')
    if action in ('status', 'receipt'):
        allowed, _ = store.manager_may_act_on_order(order.id, uid)
        if store.get_role(uid) != 'manager' or not allowed:
            return await callback.answer('Доступно менеджеру заказа', show_alert=True)
        if action == 'status':
            if payout.get('status') == 'requisites_confirmed':
                await callback.answer()
                return await callback.message.answer(f'Подтверждённые реквизиты:\n{escape_html(payout["requisites"])}', reply_markup=button('📎 Приложить чек', f'payexec:receipt:{order.id[:8]}'))
            return await callback.answer('Ожидаем подтверждённые реквизиты исполнителя', show_alert=True)
        if payout.get('status') != 'requisites_confirmed' or payout.get('amount_kopecks') is None:
            return await callback.answer('Нужны подтверждённые реквизиты и сумма', show_alert=True)
        await state.set_state(PayoutFlow.receipt)
        await state.update_data(payout_order=order.id)
        await callback.answer()
        return await callback.message.answer('После перевода пришлите чек фотографией или документом. Чек будет передан исполнителю, а заказ закрыт.')
    await callback.answer('Недоступно', show_alert=True)


@router.message(PayoutFlow.requisites)
async def requisites_message(message: Message, state: FSMContext):
    uid = message.from_user.id
    order = store.orders.get((await state.get_data()).get('payout_order'))
    payout = payout_for(order) if order else None
    if not order or order.status != 'payout_pending' or order.executor_telegram_id != uid or store.get_role(uid) != 'executor' or not payout:
        await state.clear(); return await message.answer('Выплата недоступна.')
    if payout.get('status') == 'requisites_confirmed':
        await state.clear()
        return await message.answer('Реквизиты уже подтверждены. Свяжитесь с менеджером.')
    text = (message.text or '').strip()
    if not 4 <= len(text) <= 1000:
        return await message.answer('Отправьте реквизиты текстом от 4 до 1000 символов.')
    version = uuid4().hex[:8]
    payout.update(requisites=text, requisites_version=version, status='requisites_review')
    store.save()
    await state.clear()
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='✅ Верные', callback_data=f'payexec:confirm:{order.id[:8]}:{version}'), InlineKeyboardButton(text='✏️ Неверные', callback_data=f'payexec:change:{order.id[:8]}:{version}')]])
    await message.answer(f'Проверьте реквизиты для заказа <code>{order.id[:8]}</code>:\n\n{escape_html(text)}\n\nВсё верно?', reply_markup=kb)


@router.message(PayoutFlow.receipt)
async def receipt_message(message: Message, state: FSMContext):
    uid = message.from_user.id
    order = store.orders.get((await state.get_data()).get('payout_order'))
    payout = payout_for(order) if order else None
    allowed = bool(order and store.manager_may_act_on_order(order.id, uid)[0])
    if not allowed or store.get_role(uid) != 'manager' or not payout or order.status != 'payout_pending' or payout.get('status') != 'requisites_confirmed':
        await state.clear(); return await message.answer('Выплата недоступна.')
    if message.document:
        receipt = {'kind': 'document', 'file_id': message.document.file_id}
    elif message.photo:
        receipt = {'kind': 'photo', 'file_id': message.photo[-1].file_id}
    else:
        return await message.answer('Пришлите чек фотографией или документом.')
    payout['receipt'] = receipt
    updated, error = store.complete_executor_payout(order.id, uid)
    if not updated: return await message.answer(error or 'Не удалось сохранить выплату.')
    await state.clear()
    await message.answer('✅ Перевод отмечен, чек сохранён, заказ перемещён в архив.')
    await send_receipt(message.bot, order, payout)


async def send_receipt(bot, order, payout):
    if not payout.get('receipt_pending'): return
    receipt = payout.get('receipt') or {}
    try:
        kwargs = {'chat_id': order.executor_telegram_id, 'caption': f'✅ Менеджер отметил выплату по заказу {order.id[:8]}. Чек перевода.'}
        if receipt.get('kind') == 'photo': await bot.send_photo(photo=receipt['file_id'], **kwargs)
        else: await bot.send_document(document=receipt['file_id'], **kwargs)
    except Exception:
        log.exception('Payout receipt delivery failed')
        return
    payout['receipt_pending'] = False
    store.save()
