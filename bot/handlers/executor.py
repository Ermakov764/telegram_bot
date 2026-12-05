from aiogram import F, Router
from aiogram.types import CallbackQuery, Message

from bot.executor_offers import (
    deliver_materials_to_executor,
    find_offer,
    offer_format,
    offer_keyboard,
)
from bot.formatting import order_status_label
from bot.storage import store

router = Router(name="executor")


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