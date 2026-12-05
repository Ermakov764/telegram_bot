from aiogram import F, Router
from aiogram.types import CallbackQuery, Message, InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from bot.executor_offers import (
    deliver_materials_to_executor,
    find_offer,
    offer_format,
    offer_keyboard,
)
from bot.formatting import order_status_label
from bot.storage import store
from bot.config import settings
from bot.keyboards import customer_chat_room_kb
from bot.menu_kb import main_menu_for_user
from bot.formatting import escape_html
import logging

router = Router(name="executor")
log = logging.getLogger(__name__)


class ExecutorChat(StatesGroup):
    active = State()


def _executor_id(message: Message) -> int | None:
    uid = message.from_user.id if message.from_user else None
    if uid is None or store.get_role(uid) != "executor":
        return None
    return uid


@router.message(F.text == "Предложения")
async def offers_list(message: Message) -> None:
    eid = _executor_id(message)
    if eid is None:
        await message.answer("Доступно исполнителю.")
        return
    pending = store.pending_offers_for_executor(eid)
    if not pending:
        await message.answer(
            "Нет активных предложений.\n"
            "Они появятся после подтверждения оплаты по заказу "
            "(нужен EXECUTOR_TELEGRAM_IDS в .env)."
        )
        return
    for offer in pending:
        order = store.orders.get(offer.get("order_id", ""))
        if not order:
            continue
        app = store.applications.get(order.application_id)
        await message.answer(
            offer_format(order, app, offer) + "\n\n👇 Решение:",
            reply_markup=offer_keyboard(offer["id"]),
        )


@router.callback_query(F.data.startswith("exec:offer:"))
async def offer_callback(callback: CallbackQuery) -> None:
    uid = callback.from_user.id if callback.from_user else None
    if uid is None or store.get_role(uid) != "executor":
        await callback.answer("Только для исполнителя", show_alert=True)
        return
    parts = (callback.data or "").split(":")
    if len(parts) < 4:
        await callback.answer()
        return
    action, oid = parts[2], parts[3]
    offer = find_offer(oid)
    if not offer or offer.get("status") != "pending":
        await callback.answer("Предложение уже закрыто", show_alert=True)
        return
    if int(offer.get("executor_telegram_id") or 0) != uid:
        await callback.answer("Не ваше предложение", show_alert=True)
        return

    if action == "ok":
        order, err = store.accept_executor_offer(offer["id"], executor_id=uid)
        if not order:
            await callback.answer(err or "Ошибка", show_alert=True)
            return
        await callback.answer("Заказ принят")
        if callback.message:
            await callback.message.edit_reply_markup(reply_markup=None)
            await callback.message.answer(
                f"✅ Заказ <code>{order.id[:8]}</code> в работе.\n"
                "Материалы ниже. Вопросы — «Написать менеджеру»."
            )
        bot = callback.bot
        if bot:
            await deliver_materials_to_executor(bot, order_id=order.id, executor_id=uid)
    elif action == "no":
        _, err = store.reject_executor_offer(offer["id"], executor_id=uid)
        if err:
            await callback.answer(err, show_alert=True)
            return
        await callback.answer("Отказ отправлен")
        if callback.message:
            await callback.message.edit_reply_markup(reply_markup=None)
            await callback.message.answer("Вы отказались от предложения.")
    else:
        await callback.answer()


@router.message(F.text == "Мои заказы")
async def my_orders(message: Message) -> None:
    eid = _executor_id(message)
    if eid is None:
        return
    rows = store.executor_orders(eid)
    if not rows:
        await message.answer("Пока нет заказов в работе — примите предложение.")
        return
    lines = ["<b>Ваши заказы:</b>"]
    for o in rows:
        lines.append(
            f"• <code>{o.id[:8]}</code> {o.work_type_name} — {o.topic[:40]} "
            f"({order_status_label(o.status)})"
        )
    await message.answer("\n".join(lines))


@router.message(F.text == "Написать менеджеру", F.func(lambda m: _executor_id(m) is not None))
async def choose_executor_chat(message: Message, state: FSMContext) -> None:
    await state.clear()
    rows = store.executor_orders(_executor_id(message))
    if not rows:
        await message.answer("Чат появится после принятия заказа.")
        return
    buttons = [[InlineKeyboardButton(text=f"{o.work_type_name} — {o.topic[:35]} · {o.id[:8]}",
                                     callback_data=f"exec:chat:{o.id}")] for o in rows]
    await message.answer("Выберите заказ для связи с менеджером:",
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@router.callback_query(F.data.startswith("exec:chat:"))
async def open_executor_chat(callback: CallbackQuery, state: FSMContext) -> None:
    uid = callback.from_user.id
    order = store.orders.get((callback.data or "").split(":", 2)[-1])
    if store.get_role(uid) != "executor" or not order or order.executor_telegram_id != uid or order.status in store._TERMINAL_ORDER_STATUSES:
        await callback.answer("Чат недоступен", show_alert=True)
        return
    await state.set_state(ExecutorChat.active)
    await state.update_data(executor_order_id=order.id)
    await callback.answer()
    await callback.message.answer(f"Чат с менеджером по заказу {order.id[:8]}. Отправьте сообщение или файл.",
                                  reply_markup=customer_chat_room_kb())


@router.message(ExecutorChat.active, F.text == "🏁 Выйти из диалога")
async def exit_executor_chat(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Диалог завершён.", reply_markup=main_menu_for_user(message.from_user.id))


@router.message(ExecutorChat.active)
async def executor_chat_message(message: Message, state: FSMContext) -> None:
    uid = _executor_id(message)
    data = await state.get_data()
    order = store.orders.get(data.get("executor_order_id", ""))
    if uid is None or not order or order.executor_telegram_id != uid or order.status in store._TERMINAL_ORDER_STATUSES:
        await state.clear()
        await message.answer("Чат недоступен.", reply_markup=main_menu_for_user(message.from_user.id))
        return
    attachment = None
    if message.document:
        attachment = {"file_id": message.document.file_id, "name": message.document.file_name or "файл", "kind": "document"}
    elif message.photo:
        attachment = {"file_id": message.photo[-1].file_id, "name": "Фото.jpg", "kind": "photo"}
    text = (message.text or message.caption or "").strip()
    if not text and not attachment:
        await message.answer("Отправьте текст, документ или фотографию.")
        return
    store.add_executor_message(order.id, "executor", uid, text, attachment)
    await message.answer("✓ Сообщение сохранено для менеджера.")
    recipients = {order.manager_telegram_id} if order.manager_telegram_id else settings.manager_ids()
    for manager_id in recipients:
        try:
            await message.bot.send_message(manager_id, f"💬 Новое сообщение исполнителя по заказу <code>{order.id[:8]}</code>. Откройте чат исполнителя в панели.")
        except Exception:
            log.exception("Executor chat notification failed")
