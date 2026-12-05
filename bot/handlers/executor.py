from aiogram import F, Router
from aiogram.types import CallbackQuery, Message, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton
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
import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

router = Router(name="executor")
log = logging.getLogger(__name__)


class ExecutorChat(StatesGroup):
    active = State()


class WorkSubmission(StatesGroup):
    collecting = State()


_submission_locks: dict[int, asyncio.Lock] = {}


def _deadline_label(value: str | None) -> str:
    if not value:
        return "не установлен"
    try:
        return datetime.fromisoformat(value).astimezone(ZoneInfo("Europe/Moscow")).strftime("%d.%m.%Y %H:%M МСК")
    except ValueError:
        return "не установлен"


def _executor_order(uid: int, order_id: str):
    order = store.orders.get(order_id)
    if store.get_role(uid) != "executor" or not order or order.executor_telegram_id != uid or order.status in store._TERMINAL_ORDER_STATUSES:
        return None
    return order


def _executor_id(message: Message) -> int | None:
    uid = message.from_user.id if message.from_user else None
    if uid is None or store.get_role(uid) != "executor":
        return None
    return uid


@router.message(F.text.regexp(r"^(?:🔴 )?Предложения(?: \(\d+\))?$"))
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
        from bot.executor_notify import refresh_executor_menu
        await refresh_executor_menu(message.bot, eid)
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
    store.mark_executor_offers_seen(eid, {o["id"] for o in pending})
    from bot.executor_notify import refresh_executor_menu
    await refresh_executor_menu(message.bot, eid)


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
        if order.manager_telegram_id:
            try:
                await callback.bot.send_message(order.manager_telegram_id, f"✅ Исполнитель принял заказ <code>{order.id[:8]}</code>. Заказ в работе. Откройте карточку заказа в панели.")
            except Exception:
                log.exception("Executor acceptance notification failed")
        if callback.message:
            await callback.message.edit_reply_markup(reply_markup=None)
            await callback.message.answer(
                f"✅ Заказ <code>{order.id[:8]}</code> в работе.\n"
                "Материалы ниже. Вопросы — «Написать менеджеру»."
            )
        bot = callback.bot
        if bot:
            await deliver_materials_to_executor(bot, order_id=order.id, executor_id=uid)
            from bot.executor_notify import refresh_executor_menu
            await refresh_executor_menu(bot, uid)
    elif action == "no":
        _, err = store.reject_executor_offer(offer["id"], executor_id=uid)
        if err:
            await callback.answer(err, show_alert=True)
            return
        await callback.answer("Отказ отправлен")
        if callback.message:
            await callback.message.edit_reply_markup(reply_markup=None)
            await callback.message.answer("Вы отказались от предложения.")
        from bot.executor_notify import refresh_executor_menu
        await refresh_executor_menu(callback.bot, uid)
    else:
        await callback.answer()


@router.message(F.text.regexp(r"^(?:🔴 )?Мои заказы(?: \(\d+\))?$"))
async def my_orders(message: Message) -> None:
    eid = _executor_id(message)
    if eid is None:
        return
    rows = store.executor_orders(eid)
    if not rows:
        await message.answer("Пока нет заказов в работе — примите предложение.")
        return
    buttons = [[InlineKeyboardButton(text=f"{'🔴 ' if store.executor_unread_messages(eid, o.id) else ''}{o.work_type_name} — {o.topic[:35]} · {o.id[:8]}", callback_data=f"exec:order:{o.id}")] for o in rows]
    await message.answer("<b>Ваши заказы:</b> выберите заказ, чтобы увидеть подробности.", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@router.callback_query(F.data.startswith("exec:order:"))
async def executor_order_card(callback: CallbackQuery) -> None:
    order = _executor_order(callback.from_user.id, (callback.data or "").split(":", 2)[-1])
    if not order:
        await callback.answer("Заказ недоступен", show_alert=True)
        return
    app = store.applications.get(order.application_id)
    files = len(app.draft_attachments or []) if app else 0
    rows = store.submissions_for_order(order.id)
    last = rows[-1] if rows else None
    review = f"\nПоследнее замечание: {escape_html(last.get('review_comment', '')[:1000])}" if last and last.get("status") == "revision" else ""
    text = (f"<b>Заказ {order.id[:8]}</b>\n{escape_html(order.work_type_name)} — {escape_html(order.topic)}\n"
            f"Статус: {escape_html(order_status_label(order.status))}\nСрок: {_deadline_label(order.deadline_at)}\n"
            f"Материалов: {files}\n\n{escape_html((order.description or 'Описание не указано')[:1500])}{review}")
    buttons = [[InlineKeyboardButton(text="💬 Переписка с менеджером", callback_data=f"exec:chat:{order.id}")],
               [InlineKeyboardButton(text="📎 Получить материалы", callback_data=f"exec:materials:{order.id}")]]
    if order.status == "in_progress":
        buttons.append([InlineKeyboardButton(text="📤 Сдать работу", callback_data=f"exec:submit:{order.id}")])
    await callback.answer()
    await callback.message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@router.callback_query(F.data.startswith("exec:materials:"))
async def executor_materials(callback: CallbackQuery) -> None:
    order = _executor_order(callback.from_user.id, (callback.data or "").split(":", 2)[-1])
    if not order:
        await callback.answer("Заказ недоступен", show_alert=True)
        return
    await callback.answer()
    await deliver_materials_to_executor(callback.bot, order_id=order.id, executor_id=callback.from_user.id)


@router.callback_query(F.data.startswith("exec:submit:"))
async def start_submission(callback: CallbackQuery, state: FSMContext) -> None:
    order = _executor_order(callback.from_user.id, (callback.data or "").split(":", 2)[-1])
    if not order or order.status != "in_progress":
        await callback.answer("Сдача сейчас недоступна", show_alert=True)
        return
    await state.set_state(WorkSubmission.collecting)
    from bot.executor_notify import active_executor_sessions
    active_executor_sessions.add(callback.from_user.id)
    await state.update_data(submission_order=order.id, submission_files=[], submission_comment="")
    kb = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="✅ Передать на проверку")], [KeyboardButton(text="Отменить сдачу")]], resize_keyboard=True)
    await callback.answer()
    await callback.message.answer("Пришлите до 10 документов или фотографий и, при необходимости, комментарий текстом. Затем нажмите «Передать на проверку».", reply_markup=kb)


@router.message(WorkSubmission.collecting, F.text == "Отменить сдачу")
async def cancel_submission(message: Message, state: FSMContext) -> None:
    await state.clear()
    from bot.executor_notify import active_executor_sessions
    active_executor_sessions.discard(message.from_user.id)
    await message.answer("Сдача отменена.", reply_markup=main_menu_for_user(message.from_user.id))


@router.message(WorkSubmission.collecting, F.text == "✅ Передать на проверку")
async def finish_submission(message: Message, state: FSMContext) -> None:
    uid = _executor_id(message)
    if uid is None:
        await state.clear()
        return
    async with _submission_locks.setdefault(uid, asyncio.Lock()):
        data = await state.get_data()
        row, err = store.submit_executor_work(data.get("submission_order", ""), uid, data.get("submission_files", []), data.get("submission_comment", ""))
        if not row:
            await message.answer(err or "Не удалось передать работу")
            return
        await state.clear()
    from bot.executor_notify import active_executor_sessions
    active_executor_sessions.discard(uid)
    await message.answer(f"✅ Версия {row['version']} передана на проверку.", reply_markup=main_menu_for_user(uid))
    order = store.orders[row["order_id"]]
    if order.manager_telegram_id:
        try:
            await message.bot.send_message(order.manager_telegram_id, f"📥 Исполнитель передал работу по заказу <code>{order.id[:8]}</code>. Откройте заказ в панели для проверки.")
        except Exception:
            log.exception("Work submission notification failed")


@router.message(WorkSubmission.collecting)
async def collect_submission(message: Message, state: FSMContext) -> None:
    uid = _executor_id(message)
    if uid is None:
        await state.clear()
        return
    async with _submission_locks.setdefault(uid, asyncio.Lock()):
        data = await state.get_data()
        order = _executor_order(uid, data.get("submission_order", ""))
        if not order or order.status != "in_progress":
            await state.clear()
            from bot.executor_notify import active_executor_sessions
            active_executor_sessions.discard(uid)
            await message.answer("Сдача больше недоступна.", reply_markup=main_menu_for_user(uid))
            return
        files = data.get("submission_files", [])
        item = None
        if message.document:
            item = {"file_id": message.document.file_id, "name": message.document.file_name or "файл", "kind": "document"}
        elif message.photo:
            item = {"file_id": message.photo[-1].file_id, "name": "Фото.jpg", "kind": "photo"}
        if item and len(files) >= 10:
            await message.answer("Можно приложить не более 10 файлов.")
            return
        if item:
            files.append(item)
        text = (message.text or message.caption or "").strip()
        comment = data.get("submission_comment", "")
        if text:
            comment = (comment + "\n" + text).strip()[:4000]
        if not item and not text:
            await message.answer("Пришлите документ, фотографию или текст.")
            return
        await state.update_data(submission_files=files, submission_comment=comment)
    await message.answer(f"Добавлено файлов: {len(files)}. Когда всё готово, нажмите «Передать на проверку».")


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
    from bot.executor_notify import active_executor_sessions
    active_executor_sessions.add(uid)
    await state.update_data(executor_order_id=order.id)
    await callback.answer()
    await callback.message.answer(f"Чат с менеджером по заказу {order.id[:8]}. Отправьте сообщение или файл.",
                                  reply_markup=customer_chat_room_kb())
    rows = store.executor_conversation(order.id)
    shown: set[str] = set()
    for row in rows:
        who = "Менеджер" if row.get("sender") == "manager" else "Вы"
        text = (row.get("text") or "").strip()
        attachment = row.get("attachment") or {}
        if text:
            await callback.message.answer(f"<b>{who}:</b> {escape_html(text)}")
        if attachment.get("file_id"):
            caption = f"{who}: {attachment.get('name') or 'вложение'}"[:900]
            if attachment.get("kind") == "photo":
                await callback.bot.send_photo(uid, attachment["file_id"], caption=escape_html(caption))
            else:
                await callback.bot.send_document(uid, attachment["file_id"], caption=escape_html(caption))
        if row.get("sender") == "manager" and row.get("id"):
            shown.add(row["id"])
    store.mark_executor_messages_read(uid, order.id, shown)


@router.message(ExecutorChat.active, F.text == "🏁 Выйти из диалога")
async def exit_executor_chat(message: Message, state: FSMContext) -> None:
    await state.clear()
    from bot.executor_notify import active_executor_sessions
    active_executor_sessions.discard(message.from_user.id)
    await message.answer("Диалог завершён.", reply_markup=main_menu_for_user(message.from_user.id))


@router.message(ExecutorChat.active)
async def executor_chat_message(message: Message, state: FSMContext) -> None:
    uid = _executor_id(message)
    data = await state.get_data()
    order = store.orders.get(data.get("executor_order_id", ""))
    if uid is None or not order or order.executor_telegram_id != uid or order.status in store._TERMINAL_ORDER_STATUSES:
        await state.clear()
        from bot.executor_notify import active_executor_sessions
        active_executor_sessions.discard(message.from_user.id)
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
