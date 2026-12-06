"""Отмена и возврат после оплаты, повторная рассылка офферов."""

import logging

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.formatting import escape_html, order_status_label
from bot.lifecycle import deliver_cancel_and_refund_notices
from bot.states import CancelRequest
from bot.storage import store
from bot.webapp_auth import is_manager as user_is_manager

log = logging.getLogger("lifecycle")
router = Router(name="lifecycle")


def _cancellable_orders(user_id: int):
    return [
        o
        for o in store.customer_orders_active(user_id)
        if o.status in store._ORDER_MAY_CANCEL_PAID
    ]


@router.message(Command("cancel_order"))
async def cmd_cancel_order(message: Message, state: FSMContext) -> None:
    uid = message.from_user.id
    if store.get_role(uid) != "customer":
        await message.answer("Команда доступна заказчику.")
        return
    orders = _cancellable_orders(uid)
    if not orders:
        await message.answer("Нет оплаченных заказов, которые можно отменить.")
        return
    rows = [
        [
            InlineKeyboardButton(
                text=f"{o.work_type_name}: {o.topic[:30]} ({order_status_label(o.status)})"[:60],
                callback_data=f"lc:ask:{o.id[:8]}",
            )
        ]
        for o in orders
    ]
    await message.answer(
        "Какой заказ отменить? Решение принимает менеджер, он же вернёт оплату.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(F.data.startswith("lc:ask:"))
async def cb_ask_reason(cb: CallbackQuery, state: FSMContext) -> None:
    short = cb.data.split(":", 2)[2]
    order = store.find_order_by_id_prefix(short)
    if not order or order.customer_telegram_id != cb.from_user.id:
        await cb.answer("Заказ не найден", show_alert=True)
        return
    await state.set_state(CancelRequest.reason)
    await state.update_data(cancel_order_id=order.id)
    await cb.message.answer(
        f"Опишите причину отмены заказа <code>{order.id[:8]}</code> одним сообщением. "
        "Для выхода — /cancel."
    )
    await cb.answer()


@router.message(CancelRequest.reason, F.text, ~F.text.startswith("/"))
async def got_reason(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    order_id = data.get("cancel_order_id", "")
    order, err = store.request_order_cancel(order_id, message.from_user.id, message.text)
    if err:
        await message.answer(err)
        if "причин" not in err.lower():
            await state.clear()
        return
    await state.clear()
    await message.answer("Запрос отправлен менеджеру. Мы сообщим о решении.")
    await deliver_cancel_and_refund_notices(message.bot, store)


@router.callback_query(F.data.startswith("lc:cr:"))
async def cb_decide_cancel(cb: CallbackQuery) -> None:
    if not user_is_manager(cb.from_user.id):
        await cb.answer("Только для менеджера", show_alert=True)
        return
    _, _, verdict, short = cb.data.split(":", 3)
    order = store.find_order_by_id_prefix(short)
    if not order:
        await cb.answer("Заказ не найден", show_alert=True)
        return
    if verdict == "ok":
        reason = "по запросу заказчика"
        if order.cancel_request:
            reason += f": {order.cancel_request.get('reason', '')}"
        _, err = store.cancel_paid_order(order.id, cb.from_user.id, reason=reason)
    else:
        _, err = store.decline_cancel_request(order.id, cb.from_user.id)
    if err:
        await cb.answer(err, show_alert=True)
        return
    await cb.answer("Готово")
    try:
        await cb.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await deliver_cancel_and_refund_notices(cb.bot, store)


@router.callback_query(F.data.startswith("lc:rf:done:"))
async def cb_refund_done(cb: CallbackQuery) -> None:
    if not user_is_manager(cb.from_user.id):
        await cb.answer("Только для менеджера", show_alert=True)
        return
    order = store.find_order_by_id_prefix(cb.data.rsplit(":", 1)[1])
    if not order:
        await cb.answer("Заказ не найден", show_alert=True)
        return
    _, err = store.complete_refund(order.id, cb.from_user.id)
    if err:
        await cb.answer(err, show_alert=True)
        return
    await cb.answer("Возврат отмечен")
    try:
        await cb.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await deliver_cancel_and_refund_notices(cb.bot, store)


@router.callback_query(F.data.startswith("lc:resend:"))
async def cb_resend(cb: CallbackQuery) -> None:
    if not user_is_manager(cb.from_user.id):
        await cb.answer("Только для менеджера", show_alert=True)
        return
    order = store.find_order_by_id_prefix(cb.data.rsplit(":", 1)[1])
    if not order:
        await cb.answer("Заказ не найден", show_alert=True)
        return
    created, err = store.resend_offers(order.id, cb.from_user.id)
    if err:
        await cb.answer(err, show_alert=True)
        return
    from bot.executor_offers import notify_pending_offers

    await notify_pending_offers(cb.bot, created)
    await cb.answer(f"Офферов отправлено: {len(created)}")


@router.message(Command("refund"))
async def cmd_refund(message: Message, command: CommandObject) -> None:
    """/refund <id заказа (8 символов)> <причина> — отменить оплаченный заказ с возвратом."""
    if not user_is_manager(message.from_user.id):
        return
    parts = (command.args or "").split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Формат: /refund &lt;id заказа&gt; &lt;причина&gt;")
        return
    order = store.find_order_by_id_prefix(parts[0])
    if not order:
        await message.answer("Заказ не найден.")
        return
    _, err = store.cancel_paid_order(order.id, message.from_user.id, reason=parts[1])
    if err:
        await message.answer(escape_html(err))
        return
    await message.answer(f"Заказ <code>{order.id[:8]}</code> отменён, ждёт возврата оплаты.")
    await deliver_cancel_and_refund_notices(message.bot, store)
