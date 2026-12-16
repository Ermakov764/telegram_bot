"""Ручная выплата: подтверждение реквизитов и передача чека."""
import logging
from uuid import uuid4
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message, InlineKeyboardButton, InlineKeyboardMarkup
from bot.storage import store
from bot.webapp_auth import is_executor, is_manager
from bot.formatting import escape_html
from bot.executor_compensation import format_compensation
from bot.queued_bot import access_context

router = Router(name='executor_payout')
log = logging.getLogger(__name__)

class PayoutFlow(StatesGroup):
    requisites = State()
    receipt = State()


def payout_for(order, prefix=None):
    payouts = [p for p in store.executor_payouts if p.get('order_id') == order.id]
    if prefix:
        matched = next((p for p in payouts if p.get('id', '').startswith(prefix)), None)
        if matched:
            return matched
    return next((p for p in payouts if p.get('status') != 'paid'), payouts[-1] if payouts else None)


def payout_target(order, payout):
    return payout['id'][:12] if 'stage' in payout else order.id[:8]


def payout_active(order, payout):
    return bool(order and payout and payout.get('status') != 'paid' and (order.status == 'payout_pending' or 'stage' in payout))


def button(text, data):
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=text, callback_data=data)]])


def get_order(prefix):
    payout = next((p for p in store.executor_payouts if p.get('id', '').startswith(prefix)), None)
    return store.orders.get(payout['order_id']) if payout else store.find_order_by_id_prefix(prefix)


def payout_role_available(order, role, payout=None):
    executor_id = (payout or {}).get('executor_id', order.executor_telegram_id)
    uid = order.manager_telegram_id if role == 'manager' else executor_id
    others = (order.customer_telegram_id, executor_id) if role == 'manager' else (order.customer_telegram_id, order.manager_telegram_id)
    return bool(uid and (uid not in others or store.get_role(uid) == role))


async def notify_payout_started(bot, order, payout=None):
    payout = payout or payout_for(order)
    if not payout_active(order, payout): return
    from bot.executor_payment_navigation import payments_keyboard
    keyboard = button('Указать реквизиты', f'payexec:requisites:{payout_target(order, payout)}')
    webapp_keyboard = payments_keyboard(payout.get('id', ''))
    if webapp_keyboard:
        keyboard.inline_keyboard.extend(webapp_keyboard.inline_keyboard)
    amount = payout.get('amount_kopecks')
    label = format_compensation(amount) if amount is not None else 'сумма требует уточнения'
    from bot.identifiers import order_display
    stage_label = f' · Этап {payout["stage"] + 1}' if 'stage' in payout else ''

    if not payout.get('executor_request_notified') and payout_role_available(order, 'executor', payout):
        try:
            await bot.send_message(
                payout.get('executor_id', order.executor_telegram_id),
                f'Работа по заказу <code>{order_display(order)}</code>{stage_label} принята. Начислено: {label}. Укажите реквизиты для перевода.',
                reply_markup=keyboard,
                **access_context(bot, application_id=order.application_id, order_id=order.id,
                                 required_role="executor", assignment_version=order.assignment_version),
            )
            payout['executor_request_notified'] = True
            store.save()
        except Exception:
            log.exception('Payout request to executor failed')
    if not payout.get('manager_request_notified') and payout_role_available(order, 'manager'):
        try:
            await bot.send_message(
                order.manager_telegram_id,
                f'💳 Заказ <code>{order.id[:8]}</code>: необходимо оплатить исполнителю {label}. Ожидаем подтверждённые реквизиты.',
                reply_markup=button('💳 Статус выплаты', f'payexec:status:{payout_target(order, payout)}'),
                **access_context(bot, application_id=order.application_id, order_id=order.id,
                                 required_role="manager"),
            )
            payout['manager_request_notified'] = True
            store.save()
        except Exception:
            log.exception('Payout notice to manager failed')



async def notify_requisites_change(bot, order, payout):
    if not payout.get('manager_change_notice_pending') or not payout_role_available(order, 'manager'):
        return
    try:
        await bot.send_message(
            order.manager_telegram_id,
            f'⚠️ Исполнитель изменил реквизиты по заказу <code>{order.id[:8]}</code>. Не переводите по прежним реквизитам. Если перевод уже сделан, свяжитесь с исполнителем.',
            **access_context(bot, application_id=order.application_id, order_id=order.id,
                             required_role="manager"),
        )
        payout['manager_change_notice_pending'] = False
        store.save()
    except Exception:
        log.exception('Requisites change notice failed')


async def notify_requisites_confirmed(bot, order, payout):
    if payout.get('status') != 'requisites_confirmed' or payout.get('manager_confirmed_notified') or not payout_role_available(order, 'manager'):
        return
    try:
        await bot.send_message(
            order.manager_telegram_id,
            f'✅ Исполнитель подтвердил реквизиты по заказу <code>{order.id[:8]}</code>:\n\n{escape_html(payout["requisites"])}\n\nПосле перевода приложите чек.',
            reply_markup=button('📎 Приложить чек', f'payexec:receipt:{payout_target(order, payout)}'),
            **access_context(bot, application_id=order.application_id, order_id=order.id,
                             required_role="manager"),
        )
        payout['manager_confirmed_notified'] = True
        store.save()
    except Exception:
        log.exception('Confirmed requisites notice failed')


@router.callback_query(F.data.startswith('payexec:'))
async def payout_callback(callback: CallbackQuery, state: FSMContext):
    parts = (callback.data or '').split(':')
    if len(parts) < 3: return await callback.answer('Недоступно', show_alert=True)
    action, prefix = parts[1:3]
    order = get_order(prefix)
    payout = payout_for(order, prefix) if order else None
    uid = callback.from_user.id
    if action == 'view' and order and payout and payout.get('status') == 'paid' and payout.get('executor_id', order.executor_telegram_id) == uid and is_executor(uid):
        receipt = payout.get('receipt') or {}
        await callback.answer()
        if receipt.get('kind') == 'photo':
            await callback.bot.send_photo(uid, receipt['file_id'], caption=f'Чек выплаты по заказу {order.id[:8]}')
        elif receipt.get('file_id'):
            await callback.bot.send_document(uid, receipt['file_id'], caption=f'Чек выплаты по заказу {order.id[:8]}')
        return
    if not payout_active(order, payout):
        return await callback.answer('Выплата недоступна', show_alert=True)
    if action in ('requisites', 'confirm', 'change', 'reset', 'review'):
        return await _executor_payout_action(callback, state, order, payout, action, parts, uid)
    if action == 'cancel':
        allowed = (is_executor(uid) and payout.get('executor_id', order.executor_telegram_id) == uid) or (is_manager(uid) and store.manager_may_act_on_order(order.id, uid)[0])
        if not allowed:
            return await callback.answer('Доступ запрещён', show_alert=True)
        await state.clear()
        await callback.answer('Действие отменено')
        return await callback.message.answer('Вы вернулись к заказу.')
    if action in ('status', 'receipt', 'commit', 'discard'):
        return await _manager_payout_action(callback, state, order, payout, action, parts, uid)
    await callback.answer('Недоступно', show_alert=True)


@router.message(PayoutFlow.requisites, F.text != "Мои выплаты")
async def requisites_message(message: Message, state: FSMContext):
    uid = message.from_user.id
    order = store.orders.get((await state.get_data()).get('payout_order'))
    payout = payout_for(order, (await state.get_data()).get('payout_id')) if order else None
    if not payout_active(order, payout) or payout.get('executor_id', order.executor_telegram_id) != uid or not is_executor(uid):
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
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='✅ Верные', callback_data=f'payexec:confirm:{payout_target(order, payout)}:{version}'), InlineKeyboardButton(text='✏️ Неверные', callback_data=f'payexec:change:{payout_target(order, payout)}:{version}')]])
    await message.answer(f'Проверьте реквизиты для заказа <code>{order.id[:8]}</code>:\n\n{escape_html(text)}\n\nВсё верно?', reply_markup=kb)


@router.message(PayoutFlow.receipt)
async def receipt_message(message: Message, state: FSMContext):
    uid = message.from_user.id
    order = store.orders.get((await state.get_data()).get('payout_order'))
    payout = payout_for(order, (await state.get_data()).get('payout_id')) if order else None
    allowed = bool(order and store.manager_may_act_on_order(order.id, uid)[0])
    if not allowed or store.get_role(uid) != 'manager' or not payout_active(order, payout) or payout.get('status') != 'requisites_confirmed':
        await state.clear(); return await message.answer('Выплата недоступна.')
    if message.document:
        receipt = {'kind': 'document', 'file_id': message.document.file_id}
    elif message.photo:
        receipt = {'kind': 'photo', 'file_id': message.photo[-1].file_id}
    else:
        return await message.answer('Пришлите чек фотографией или документом.')
    version = uuid4().hex[:8]
    payout['receipt_draft'] = {'receipt': receipt, 'version': version, 'requisites_version': payout.get('requisites_version'), 'manager_id': uid}
    store.save()
    await state.clear()
    amount = format_compensation(payout['amount_kopecks']) if payout.get('amount_kopecks') is not None else 'не указана'
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='✅ Подтвердить перевод', callback_data=f'payexec:commit:{payout_target(order, payout)}:{version}')], [InlineKeyboardButton(text='🗑 Удалить чек', callback_data=f'payexec:discard:{payout_target(order, payout)}')]])
    await message.answer(f'Проверьте перед подтверждением:\nСумма: {amount}\nРеквизиты: {escape_html(payout["requisites"])}\nЧек сохранён как черновик. Деньги уже переведены?', reply_markup=kb)



async def send_receipt(bot, order, payout):
    if not payout.get('receipt_pending') or not payout_role_available(order, 'executor', payout): return
    receipt = payout.get('receipt') or {}
    from bot.executor_payment_navigation import payments_keyboard
    from bot.identifiers import order_display
    keyboard = payments_keyboard(payout.get('id', ''))
    stage_label = f' · Этап {payout["stage"] + 1}' if 'stage' in payout else ''
    caption = f'Менеджер отметил перевод по заказу {order_display(order)}{stage_label}. Сумма {format_compensation(payout.get("amount_kopecks") or 0)}. Подтвердите получение в разделе «Мои выплаты».'
    ctx = access_context(bot, application_id=order.application_id, order_id=order.id,
                         required_role="executor", assignment_version=order.assignment_version,
                         sensitive=True)
    try:
        kwargs = {'chat_id': payout.get('executor_id', order.executor_telegram_id), 'caption': caption, 'reply_markup': keyboard}
        if str(receipt.get('file_id', '')).startswith('ufs:'):
            await bot.send_message(kwargs['chat_id'], caption, reply_markup=keyboard, **ctx)
        elif receipt.get('kind') == 'photo': await bot.send_photo(photo=receipt['file_id'], **kwargs, **ctx)
        else: await bot.send_document(document=receipt['file_id'], **kwargs, **ctx)
    except Exception:
        log.exception('Payout receipt delivery failed')
        return
    payout['receipt_pending'] = False
    store.save()


async def _executor_payout_action(callback, state, order, payout, action, parts, uid):
    if not is_executor(uid) or payout.get('executor_id', order.executor_telegram_id) != uid:
        return await callback.answer('Доступно исполнителю заказа', show_alert=True)
    if action == 'review':
        if payout.get('status') != 'requisites_review' or not payout.get('requisites') or not payout.get('requisites_version'):
            return await callback.answer('Реквизиты уже изменены', show_alert=True)
        ver = payout['requisites_version']
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='✅ Верные', callback_data=f'payexec:confirm:{payout_target(order, payout)}:{ver}'), InlineKeyboardButton(text='✏️ Неверные', callback_data=f'payexec:change:{payout_target(order, payout)}:{ver}')]])
        await callback.answer()
        return await callback.message.answer(f'Проверьте реквизиты:\n\n{escape_html(payout["requisites"])}', reply_markup=kb)
    if action in ('confirm', 'change') and (len(parts) != 4 or parts[3] != payout.get('requisites_version') or payout.get('status') != 'requisites_review'):
        return await callback.answer('Реквизиты уже изменены или подтверждены', show_alert=True)
    if action == 'confirm':
        payout['status'] = 'requisites_confirmed'
        payout['manager_confirmed_notified'] = False
        store.save()
        await callback.answer('Реквизиты подтверждены')
        await callback.message.answer('✅ Реквизиты подтверждены. Менеджер выполнит перевод.')
        await notify_requisites_confirmed(callback.bot, order, payout)
        return
    if payout.get('status') == 'requisites_confirmed':
        if action != 'reset':
            await callback.answer()
            return await callback.message.answer('Реквизиты подтверждены. Если менеджер уже выполнил перевод, сначала свяжитесь с ним.', reply_markup=button('✏️ Изменить реквизиты', f'payexec:reset:{payout_target(order, payout)}'))
        payout.update(status='pending', requisites_version=uuid4().hex[:8], manager_confirmed_notified=False, manager_change_notice_pending=True)
        payout.pop('receipt_draft', None)
        store.save()
        await notify_requisites_change(callback.bot, order, payout)
    await state.set_state(PayoutFlow.requisites)
    await state.update_data(payout_order=order.id, payout_id=payout.get('id'))
    await callback.answer()
    return await callback.message.answer('Отправьте реквизиты одним текстовым сообщением. Не отправляйте CVV, PIN или коды подтверждения.', reply_markup=button('Отмена', f'payexec:cancel:{payout_target(order, payout)}'))

async def _manager_payout_action(callback, state, order, payout, action, parts, uid):
    allowed, _ = store.manager_may_act_on_order(order.id, uid)
    if store.get_role(uid) != 'manager' or not allowed:
        return await callback.answer('Доступно менеджеру заказа', show_alert=True)
    if action == 'discard':
        payout.pop('receipt_draft', None)
        store.save()
        await state.clear()
        await callback.answer('Черновик чека удалён')
        return await callback.message.answer('Можно приложить другой чек.', reply_markup=button('📎 Приложить чек', f'payexec:receipt:{payout_target(order, payout)}'))
    if action == 'commit':
        draft = payout.get('receipt_draft') or {}
        if len(parts) != 4 or parts[3] != draft.get('version') or draft.get('requisites_version') != payout.get('requisites_version'):
            return await callback.answer('Черновик устарел. Проверьте реквизиты и приложите чек заново.', show_alert=True)
        payout['receipt'] = draft['receipt']
        updated, error = store.complete_executor_payout(order.id, uid, payout_id=payout.get('id'))
        if not updated:
            payout.pop('receipt', None)
            return await callback.answer(error or 'Не удалось сохранить выплату.', show_alert=True)
        payout.pop('receipt_draft', None)
        store.save()
        await state.clear()
        await callback.answer('Перевод подтверждён')
        await callback.message.answer('✅ Перевод отмечен, чек сохранён.')
        await send_receipt(callback.bot, order, payout)
        return
    if action == 'status':
        if payout.get('status') == 'requisites_confirmed':
            draft = payout.get('receipt_draft') or {}
            if draft.get('version'):
                await callback.answer()
                kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='✅ Подтвердить перевод', callback_data=f'payexec:commit:{payout_target(order, payout)}:{draft["version"]}')], [InlineKeyboardButton(text='🗑 Удалить чек', callback_data=f'payexec:discard:{payout_target(order, payout)}')]])
                amount = format_compensation(payout['amount_kopecks']) if payout.get('amount_kopecks') is not None else 'не указана'
                return await callback.message.answer(f'Чек сохранён как черновик. Сумма: {amount}\nРеквизиты: {escape_html(payout["requisites"])}\nПроверьте чек в панели и подтвердите перевод.', reply_markup=kb)
            await callback.answer()
            return await callback.message.answer(f'Подтверждённые реквизиты:\n{escape_html(payout["requisites"])}', reply_markup=button('📎 Приложить чек', f'payexec:receipt:{payout_target(order, payout)}'))
        return await callback.answer('Ожидаем подтверждённые реквизиты исполнителя', show_alert=True)
    if payout.get('status') != 'requisites_confirmed' or payout.get('amount_kopecks') is None:
        return await callback.answer('Нужны подтверждённые реквизиты и сумма', show_alert=True)
    await state.set_state(PayoutFlow.receipt)
    await state.update_data(payout_order=order.id, payout_id=payout.get('id'))
    await callback.answer()
    return await callback.message.answer('После перевода пришлите чек фотографией или документом. Перед закрытием заказа потребуется подтверждение.', reply_markup=button('Отмена', f'payexec:cancel:{payout_target(order, payout)}'))
