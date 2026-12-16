"""Пауза предложений и запрос исполнителя на переназначение."""
import logging
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from bot.storage import store
from bot.webapp_auth import is_executor
from bot.formatting import escape_html
from bot.menu_kb import main_menu_for_user
from bot.queued_bot import access_context

router = Router(name='executor_difficulty')
log = logging.getLogger(__name__)

class Difficulty(StatesGroup):
    reason = State()

@router.message(F.text.in_({'⏸ Пауза предложений', '▶️ Снять паузу'}))
async def toggle_pause(message: Message):
    uid = message.from_user.id
    if not is_executor(uid): return
    if message.text == '⏸ Пауза предложений':
        if uid not in store.executor_paused: store.executor_paused.append(uid)
        text = 'Пауза включена. Новые предложения не поступают; принятые заказы остаются в работе.'
    else:
        if uid in store.executor_paused: store.executor_paused.remove(uid)
        text = 'Пауза снята. Вы снова можете получать предложения.'
    store.save()
    await message.answer(text, reply_markup=main_menu_for_user(uid))
    if uid not in store.executor_paused:
        from bot.executor_offers import sync_executor_offers
        await sync_executor_offers(message.bot, uid)

@router.callback_query(F.data.startswith('difficulty:open:'))
async def open_difficulty(callback: CallbackQuery, state: FSMContext):
    uid = callback.from_user.id
    order = store.find_order_by_id_prefix((callback.data or '').split(':')[-1])
    if not is_executor(uid) or not order or order.executor_telegram_id != uid or order.status != 'in_progress':
        return await callback.answer('Действие недоступно', show_alert=True)
    await state.set_state(Difficulty.reason); await state.update_data(difficulty_order=order.id)
    await callback.answer(); await callback.message.answer('Опишите, почему не можете продолжить работу. Менеджер решит вопрос о переназначении. Отмена: /cancel.')

@router.message(Difficulty.reason, F.text, ~F.text.startswith("/"))
async def difficulty_reason(message: Message, state: FSMContext):
    uid=message.from_user.id
    if not is_executor(uid):
        await state.clear(); return await message.answer('Действие недоступно.')
    reason=(message.text or '').strip()
    order, error=store.request_reassignment((await state.get_data()).get('difficulty_order',''),uid,reason)
    if not order: return await message.answer(error or 'Не удалось сохранить обращение.')
    await state.clear()
    await message.answer('⚠️ Запрос сохранён. Менеджеру придёт уведомление; до его решения сдача работы приостановлена.', reply_markup=main_menu_for_user(uid))
    await notify_difficulties(message.bot)

async def notify_difficulties(bot):
    for order in list(store.orders.values()):
        for update in order.reassignment_updates:
            if not update.get('pending') or not update.get('recipient'): continue
            text = (f'По заказу <code>{order.id[:8]}</code> менеджер начал подбор другого исполнителя.' if update.get('kind') == 'customer' else f'Менеджер снял вас с заказа <code>{order.id[:8]}</code> и начал подбор другого исполнителя.')
            try:
                role = None if update.get('kind') == 'customer' else 'executor'
                await bot.send_message(
                    update['recipient'], text,
                    **access_context(bot, application_id=order.application_id, order_id=order.id,
                                     required_role=role,
                                     assignment_version=order.assignment_version if role == 'executor' else None),
                )
                update['pending'] = False; store.save()
            except Exception: log.exception('Reassignment update failed')
        if order.resume_notice_pending and order.executor_telegram_id:
            try:
                await bot.send_message(
                    order.executor_telegram_id,
                    f'✅ Менеджер возобновил работу по заказу <code>{order.id[:8]}</code>. Уточните детали в переписке.',
                    **access_context(bot, application_id=order.application_id, order_id=order.id,
                                     required_role="executor", assignment_version=order.assignment_version),
                )
                order.resume_notice_pending = False; store.save()
            except Exception: log.exception('Resume notice failed')
        if not order.reassignment_notice_pending or not order.manager_telegram_id: continue
        try:
            await bot.send_message(
                order.manager_telegram_id,
                f'⚠️ Исполнитель не может выполнить заказ <code>{order.id[:8]}</code>.\nПричина: {escape_html(order.reassignment_reason[:800])}\nОткройте заказ в панели и решите вопрос о переназначении.',
                **access_context(bot, application_id=order.application_id, order_id=order.id,
                                 required_role="manager"),
            )
            order.reassignment_notice_pending=False; store.save()
        except Exception: log.exception('Reassignment request notice failed')
