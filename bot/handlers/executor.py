from aiogram import F, Router
from aiogram.types import CallbackQuery, Message, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from bot.executor_offers import (
    find_offer,
    offer_format,
    offer_keyboard,
)
from bot.formatting import order_status_label
from bot.storage import store
from bot.webapp_auth import is_executor
from bot.executor_limits import check_executor_send_quota, consume_executor_send_quota, attachment_too_large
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


def _executor_order(uid: int, order_id: str, *, include_closed: bool = False):
    order = store.orders.get(order_id)
    if not is_executor(uid) or not order or order.executor_telegram_id != uid or (not include_closed and order.status in store._TERMINAL_ORDER_STATUSES):
        return None
    return order


def _executor_id(message: Message) -> int | None:
    uid = message.from_user.id if message.from_user else None
    if uid is None or not is_executor(uid):
        return None
    return uid


def _reply_target(message: Message, order_id: str | None = None):
    uid = _executor_id(message)
    reply = message.reply_to_message
    if uid is None or not reply:
        return None
    for row in reversed(store.executor_messages):
        order = _executor_order(uid, row.get("order_id", ""))
        if (order and row.get("assignment_version", 0) == order.assignment_version and (not order_id or order.id == order_id) and row.get("sender") == "manager"
                and reply.message_id in (row.get("telegram_message_id"), row.get("notification_message_id"))):
            return row
    return None


def _file_size(message: Message) -> int | None:
    if message.document:
        return getattr(message.document, "file_size", None)
    if message.photo:
        return getattr(message.photo[-1], "file_size", None)
    return None


async def _check_send(message: Message, uid: int, cost: int = 1) -> bool:
    if attachment_too_large(_file_size(message)):
        await message.answer(f"Файл слишком большой. Максимум: {settings.customer_max_file_mb} МБ.")
        return False
    allowed, reason = check_executor_send_quota(uid, cost)
    if not allowed:
        await message.answer(reason)
        return False
    consume_executor_send_quota(uid, cost)
    return True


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
    if uid is None or not is_executor(uid):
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
        if order.manager_telegram_id and order.manager_telegram_id != uid:
            try:
                await callback.bot.send_message(order.manager_telegram_id, f"✅ Исполнитель принял заказ <code>{order.id[:8]}</code>. Заказ в работе. Откройте карточку заказа в панели.")
            except Exception:
                log.exception("Executor acceptance notification failed")
        if callback.message:
            await callback.message.edit_reply_markup(reply_markup=None)
            await callback.message.answer(
                f"✅ Заказ <code>{order.id[:8]}</code> в работе.\n"
                "Материалы доступны в карточке заказа: «Материалы и файлы». "
                "Вопросы — «Написать менеджеру»."
            )
        bot = callback.bot
        if bot:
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
        from bot.executor_offers import notify_pending_offers
        from bot.executor_notify import refresh_executor_menu

        order_id = str((next((o for o in store.executor_offers if o.get("id") == offer["id"]), {}) or {}).get("order_id") or "")
        pending = [
            row for row in store.executor_offers
            if row.get("order_id") == order_id
            and row.get("status") == "pending"
            and not row.get("notified_at")
        ]
        if pending:
            await notify_pending_offers(callback.bot, pending)
        await refresh_executor_menu(callback.bot, uid)
    else:
        await callback.answer()


@router.message(F.text == "Мои выплаты", F.func(lambda m: _executor_id(m) is not None))
async def my_payments(message: Message, state: FSMContext) -> None:
    from bot.executor_payment_navigation import payments_keyboard
    await state.clear()
    from bot.executor_notify import active_executor_sessions
    active_executor_sessions.discard(message.from_user.id)
    keyboard = payments_keyboard()
    if keyboard is None:
        await message.answer("Экран выплат временно недоступен. Статус можно посмотреть в карточке заказа.")
        return
    await message.answer("Мои выплаты\nНачисления, переводы и чеки по всем вашим заказам.", reply_markup=keyboard)


@router.message(
    F.text.regexp(r"^(?:🔴 )?Мои заказы(?: \(\d+\))?$"),
    F.func(lambda message: bool(message.from_user) and store.get_role(message.from_user.id) == "executor"),
)
async def my_orders(message: Message) -> None:
    eid = _executor_id(message)
    if eid is None:
        return
    text, kb = _executor_orders_page(eid, 0)
    await message.answer(text, reply_markup=kb)


def _executor_orders_page(eid: int, page: int, mode: str = "active"):
    rows = ([o for o in store.orders.values() if o.executor_telegram_id == eid and o.status in store._TERMINAL_ORDER_STATUSES] if mode == "archive" else store.executor_orders(eid))
    rows.sort(key=lambda o: (not bool(store.executor_unread_messages(eid, o.id)), o.deadline_at or "9999", o.created_at))
    pages = max(1, (len(rows) + 7) // 8)
    page = max(0, min(page, pages - 1))
    def label(o):
        paid = next((p for p in store.executor_payouts if p.get("order_id") == o.id and p.get("status") == "paid" and p.get("paid_at")), None) if mode == "archive" else None
        date = f" · выплата {_deadline_label(paid['paid_at'])}" if paid else ""
        return f"{'🔴 ' if store.executor_unread_messages(eid, o.id) else ''}{o.work_type_name} — {o.topic[:35]} · {o.id[:8]}{date}"
    buttons = [[InlineKeyboardButton(text=label(o), callback_data=f"exec:order:{o.id}")] for o in rows[page * 8:(page + 1) * 8]]
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="◀️ Назад", callback_data=f"exec:orders:{mode}:{page - 1}"))
    if page + 1 < pages:
        nav.append(InlineKeyboardButton(text="Далее ▶️", callback_data=f"exec:orders:{mode}:{page + 1}"))
    if nav:
        buttons.append(nav)
    buttons.append([InlineKeyboardButton(text="📦 Архив" if mode == "active" else "📂 Активные", callback_data=f"exec:orders:{'archive' if mode == 'active' else 'active'}:0")])
    return f"<b>{'Архив заказов' if mode == 'archive' else 'Ваши заказы'}</b> · страница {page + 1}/{pages}\nВыберите заказ, чтобы увидеть подробности.", InlineKeyboardMarkup(inline_keyboard=buttons)


@router.callback_query(F.data.startswith("exec:orders:"))
async def executor_orders_page(callback: CallbackQuery) -> None:
    uid = callback.from_user.id
    raw = (callback.data or "").split(":")[-1]
    if not is_executor(uid) or not raw.isdigit():
        await callback.answer("Список недоступен", show_alert=True)
        return
    parts = (callback.data or "").split(":")
    mode = parts[2] if len(parts) == 4 and parts[2] in {"active", "archive"} else "active"
    text, kb = _executor_orders_page(uid, int(raw), mode)
    await callback.answer()
    await callback.message.edit_text(text, reply_markup=kb)


@router.callback_query(F.data.startswith("exec:order:"))
async def executor_order_card(callback: CallbackQuery, state: FSMContext) -> None:
    uid = callback.from_user.id
    order = _executor_order(callback.from_user.id, (callback.data or "").split(":", 2)[-1], include_closed=True)
    if not order:
        await callback.answer("Заказ недоступен", show_alert=True)
        return
    if await state.get_state() == ExecutorChat.active.state:
        await state.clear()
        from bot.executor_notify import active_executor_sessions
        active_executor_sessions.discard(callback.from_user.id)
        await callback.message.answer("Меню исполнителя", reply_markup=main_menu_for_user(callback.from_user.id))
    app = store.applications.get(order.application_id)
    files = len(app.draft_attachments or []) if app else 0
    rows = [r for r in store.submissions_for_order(order.id) if r.get("executor_id") == callback.from_user.id]
    last = rows[-1] if rows else None
    review = f"\nПоследнее замечание: {escape_html(last.get('review_comment', '')[:1000])}" if last and last.get("status") == "revision" else ""
    unread = store.executor_unread_messages(callback.from_user.id, order.id)
    messages = store.executor_conversation_for(order.id, callback.from_user.id)
    latest = next((r for r in reversed(messages) if r.get("sender") == "manager"), None)
    preview = ((latest.get("text") or "📎 Вложение")[:120] if latest else "")
    message_summary = f"\n🔴 Новых сообщений: {len(unread)}" if unread else ""
    if preview:
        message_summary += f"\nПоследнее от менеджера: {escape_html(preview)}"
    from bot.executor_compensation import format_compensation
    payout_line = f"\nВознаграждение: {format_compensation(order.executor_payout_kopecks)}" if order.executor_payout_kopecks is not None else ""
    from bot.application_details import format_application_details
    application_details = format_application_details(app) if app else ""
    from bot.identifiers import order_display

    text = (f"<b>Заказ {order_display(order)}</b>\n{escape_html(order.work_type_name)} — {escape_html(order.topic)}\n"
            f"Статус: {escape_html(order_status_label(order.status))}\nСрок: {_deadline_label(order.deadline_at)}\n"
            f"Материалов: {files}{payout_line}{message_summary}\n\n{application_details}{escape_html((order.description or 'Описание не указано')[:1500])}{review}")
    if app and app.payment_stages:
        stage = app.payment_stages[app.current_stage]
        text += f"\n\n<b>Часть {app.current_stage + 1} из {len(app.payment_stages)}</b>\n{escape_html(stage['description'])}"
    closed = order.status in store._TERMINAL_ORDER_STATUSES
    buttons = [[InlineKeyboardButton(text="📜 История переписки" if closed else "💬 Переписка с менеджером", callback_data=f"exec:hist:{order.id}:0" if closed else f"exec:chat:{order.id}")],
               [InlineKeyboardButton(text="📎 Материалы и файлы", callback_data=f"exec:materials:{order.id}")]]
    from bot.executor_payment_navigation import payments_keyboard
    payments_kb = payments_keyboard()
    if payments_kb:
        buttons.extend(payments_kb.inline_keyboard)
    payouts = [p for p in store.executor_payouts if p.get("order_id") == order.id
               and p.get("executor_id", order.executor_telegram_id) == uid]
    if payouts:
        from bot.payout_view import payout_row
        for payout in payouts:
            row = payout_row(store, payout, order)
            label = row["stage_name"] or "Выплата"
            amount = format_compensation(row["amount"]) if row["amount"] is not None else "сумма уточняется"
            text += f"\n{escape_html(label)} · {amount} · {row['label']}"
            statement = row["statement"]
            for line in statement.get("lines", []):
                if line.get("amount_kopecks"):
                    text += f"\n• {escape_html(str(line.get('label') or ''))} · {format_compensation(line['amount_kopecks'])}"
            if not payments_kb:
                from bot.executor_payout import payout_target
                target = payout_target(order, payout)
                if payout.get("status") == "paid" and payout.get("receipt"):
                    buttons.append([InlineKeyboardButton(text="Чек выплаты", callback_data=f"payexec:view:{target}")])
                elif payout.get("status") != "paid":
                    action = "review" if payout.get("status") == "requisites_review" else "requisites"
                    buttons.append([InlineKeyboardButton(text="Реквизиты для выплаты", callback_data=f"payexec:{action}:{target}")])
    if order.status == "in_progress":
        buttons.append([InlineKeyboardButton(text="⚠️ Не могу выполнить", callback_data=f"difficulty:open:{order.id[:8]}")])
    if rows:
        buttons.append([InlineKeyboardButton(text="📋 История сдач", callback_data=f"exec:versions:{order.id}:0")])
    if order.status == "in_progress":
        buttons.append([InlineKeyboardButton(text="📤 Сдать работу", callback_data=f"exec:submit:{order.id}")])
    await callback.answer()
    await callback.message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    shown_events = {r["id"] for r in unread if r.get("sender") == "system" and r.get("id")}
    if shown_events:
        store.mark_executor_messages_read(callback.from_user.id, order.id, shown_events)
        from bot.executor_notify import refresh_executor_menu
        await refresh_executor_menu(callback.bot, callback.from_user.id)


def _executor_material_entries(order, section: str) -> list[tuple[str, dict]]:
    app = store.applications.get(order.application_id)
    if section == "source":
        if app and "package" in app.manager_panel:
            from bot.manager_panel import file_catalog
            catalog = file_catalog(store, app)
            stage = app.payment_stages[app.current_stage] if app.payment_stages else {}
            package = stage.get("material_package") or app.manager_panel["package"]
            return [(entry.get("note") or "Материалы ТЗ", catalog[entry["id"]]) for entry in package.get("files", []) if entry["id"] in catalog and entry.get("stage", "all") in {"all", str(app.current_stage)}]
        return [("Материалы заказчика", a) for a in ((app.draft_attachments or []) if app else []) if a.get("file_id")]
    if section == "chat":
        return [("Менеджер" if r.get("sender") == "manager" else "Вы", r["attachment"]) for r in store.executor_conversation_for(order.id, order.executor_telegram_id) if (r.get("attachment") or {}).get("file_id")]
    if section == "work":
        return [(f"Версия {r.get('version', '?')}", f) for r in store.submissions_for_order(order.id) if r.get("executor_id") == order.executor_telegram_id for f in r.get("files", []) if f.get("file_id")]
    return []


def _materials_page(order, section: str, page: int):
    entries = _executor_material_entries(order, section)
    pages = max(1, (len(entries) + 7) // 8); page = max(0, min(page, pages - 1))
    labels = {"source": "Материалы заказчика", "chat": "Файлы переписки", "work": "Сданные работы"}
    rows = [[InlineKeyboardButton(text=f"{'✓ ' if section == key else ''}{label}", callback_data=f"exec:ml:{order.id}:{key}:0")] for key, label in labels.items()]
    for i, (origin, item) in enumerate(entries[page * 8:(page + 1) * 8], start=page * 8):
        rows.append([InlineKeyboardButton(text=f"📎 {origin} · {(item.get('name') or 'Файл')[:30]}", callback_data=f"exec:mf:{order.id}:{section}:{i}")])
    nav = []
    if page: nav.append(InlineKeyboardButton(text="◀️", callback_data=f"exec:ml:{order.id}:{section}:{page-1}"))
    if page + 1 < pages: nav.append(InlineKeyboardButton(text="▶️", callback_data=f"exec:ml:{order.id}:{section}:{page+1}"))
    if nav: rows.append(nav)
    rows.append([InlineKeyboardButton(text="← К заказу", callback_data=f"exec:order:{order.id}")])
    return f"📎 <b>{labels[section]}</b> · {len(entries)} файлов · {page + 1}/{pages}\nВыберите файл.", InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data.startswith("exec:materials:"))
async def executor_materials(callback: CallbackQuery) -> None:
    order = _executor_order(callback.from_user.id, (callback.data or "").split(":", 2)[-1], include_closed=True)
    if not order: return await callback.answer("Заказ недоступен", show_alert=True)
    text, kb = _materials_page(order, "source", 0)
    await callback.answer()
    await callback.message.answer(text, reply_markup=kb)


@router.callback_query(F.data.startswith("exec:ml:"))
async def executor_materials_page(callback: CallbackQuery) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 5 or parts[3] not in {"source", "chat", "work"} or not parts[4].isdigit(): return await callback.answer("Недоступно", show_alert=True)
    order = _executor_order(callback.from_user.id, parts[2], include_closed=True)
    if not order: return await callback.answer("Заказ недоступен", show_alert=True)
    text, kb = _materials_page(order, parts[3], int(parts[4]))
    await callback.answer(); await callback.message.edit_text(text, reply_markup=kb)


@router.callback_query(F.data.startswith("exec:mf:"))
async def executor_material_file(callback: CallbackQuery) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 5 or parts[3] not in {"source", "chat", "work"} or not parts[4].isdigit(): return await callback.answer("Недоступно", show_alert=True)
    order = _executor_order(callback.from_user.id, parts[2], include_closed=True)
    if not order: return await callback.answer("Заказ недоступен", show_alert=True)
    entries = _executor_material_entries(order, parts[3]); index = int(parts[4])
    if index >= len(entries): return await callback.answer("Файл не найден", show_alert=True)
    await callback.answer()
    await _send_executor_file(callback.bot, callback.from_user.id, entries[index][1], entries[index][0])


@router.callback_query(F.data.startswith("exec:versions:"))
async def executor_versions(callback: CallbackQuery) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 4 or not parts[3].isdigit(): return await callback.answer("Недоступно", show_alert=True)
    order = _executor_order(callback.from_user.id, parts[2], include_closed=True)
    if not order: return await callback.answer("Заказ недоступен", show_alert=True)
    rows = list(reversed([r for r in store.submissions_for_order(order.id) if r.get("executor_id") == callback.from_user.id])); pages = max(1, (len(rows)+4)//5); page = min(int(parts[3]), pages-1)
    labels = {"review": "ожидает проверки", "accepted": "принята", "revision": "возвращена на доработку"}
    lines = [f"📋 <b>История сдач · {order.id[:8]}</b> · {page+1}/{pages}"]
    for row in rows[page*5:(page+1)*5]:
        lines.append(f"\n<b>Версия {row.get('version')}</b> · {labels.get(row.get('status'), 'статус неизвестен')}\nОтправлена: {escape_html((row.get('submitted_at') or '')[:16].replace('T', ' '))} UTC · файлов: {len(row.get('files', []))}" + (f"\nЗамечания: {escape_html(row['review_comment'][:80])}" if row.get('review_comment') else ""))
    nav=[]
    if page: nav.append(InlineKeyboardButton(text="◀️", callback_data=f"exec:versions:{order.id}:{page-1}"))
    if page+1<pages: nav.append(InlineKeyboardButton(text="▶️", callback_data=f"exec:versions:{order.id}:{page+1}"))
    buttons = ([nav] if nav else []) + [[InlineKeyboardButton(text="📎 Файлы работ", callback_data=f"exec:ml:{order.id}:work:0")], [InlineKeyboardButton(text="← К заказу", callback_data=f"exec:order:{order.id}")]]
    await callback.answer(); await callback.message.answer("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


async def _send_executor_file(bot, uid: int, attachment: dict, caption: str) -> None:
    try:
        if attachment.get("kind") == "photo":
            await bot.send_photo(uid, attachment["file_id"], caption=caption)
        else:
            await bot.send_document(uid, attachment["file_id"], caption=caption)
    except Exception:
        log.exception("Executor file delivery failed")
        await bot.send_message(uid, "Не удалось отправить один из файлов. Попробуйте позже.")


@router.callback_query(F.data.startswith("exec:submit:"))
async def start_submission(callback: CallbackQuery, state: FSMContext) -> None:
    order = _executor_order(callback.from_user.id, (callback.data or "").split(":", 2)[-1])
    if not order or order.status != "in_progress":
        await callback.answer("Сдача сейчас недоступна", show_alert=True)
        return
    await state.set_state(WorkSubmission.collecting)
    from bot.executor_notify import active_executor_sessions
    active_executor_sessions.add(callback.from_user.id)
    draft = store.executor_submission_drafts.get(order.id, {})
    seed = list(draft.get("files", []))
    prior = store.submissions_for_order(order.id)
    previous = prior[-1] if prior else None
    if previous and previous.get("file_reviews"):
        existing = {item.get("file_id") for item in seed if item.get("file_id")}
        for idx, review in (previous.get("file_reviews") or {}).items():
            if review.get("state") != "approved":
                continue
            try:
                file_index = int(idx)
            except (TypeError, ValueError):
                continue
            source_files = previous.get("files") or []
            if file_index < 0 or file_index >= len(source_files):
                continue
            source = source_files[file_index]
            if not source.get("file_id") or source["file_id"] in existing:
                continue
            seed.append({**source, "reuseFromIndex": file_index})
            existing.add(source["file_id"])
    await state.update_data(submission_order=order.id, submission_files=seed, submission_comment=draft.get("comment", ""))
    kb = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="✅ Передать на проверку")], [KeyboardButton(text="Отменить сдачу")]], resize_keyboard=True)
    await callback.answer()
    await callback.message.answer((f"Черновик восстановлен: файлов {len(draft.get('files', []))}.\n" if draft else "") + "Пришлите до 10 документов или фотографий и, при необходимости, комментарий текстом. Затем нажмите «Передать на проверку».", reply_markup=kb)


@router.message(WorkSubmission.collecting, F.text == "Отменить сдачу")
async def cancel_submission(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    store.executor_submission_drafts.pop(data.get("submission_order", ""), None)
    store.save()
    await state.clear()
    from bot.executor_notify import active_executor_sessions
    active_executor_sessions.discard(message.from_user.id)
    await message.answer("Сдача отменена.", reply_markup=main_menu_for_user(message.from_user.id))


def _draft_token(data: dict) -> str:
    import hashlib, json
    raw = json.dumps([data.get("submission_order"), data.get("submission_files", []), data.get("submission_comment", "")], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:10]


def _submission_preview(data: dict):
    files = data.get("submission_files", [])
    comment = data.get("submission_comment", "")
    token = _draft_token(data)
    lines = [f"<b>Проверьте работу · заказ {escape_html((data.get('submission_order') or '')[:8])}</b>", f"Файлов: {len(files)}/10"]
    lines.extend(f"{i + 1}. {escape_html((item.get('name') or 'Файл')[:35])}" for i, item in enumerate(files))
    lines.append("\nКомментарий: " + (escape_html(comment[:200]) if comment else "не указан"))
    buttons = [[InlineKeyboardButton(text=f"🗑 Удалить {i + 1}: {(item.get('name') or 'Файл')[:24]}", callback_data=f"exec:draftdel:{i}:{token}")] for i, item in enumerate(files)]
    buttons.append([InlineKeyboardButton(text="✏️ Изменить комментарий", callback_data=f"exec:draftcomment:{token}")])
    if files:
        buttons.append([InlineKeyboardButton(text="✅ Подтвердить сдачу", callback_data=f"exec:draftsend:{token}")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=buttons)


@router.message(WorkSubmission.collecting, F.text == "✅ Передать на проверку")
async def finish_submission(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    if not _executor_order(_executor_id(message), data.get("submission_order", "")):
        return await message.answer("Сдача недоступна.")
    text, kb = _submission_preview(data)
    await message.answer(text, reply_markup=kb)


@router.callback_query(F.data.startswith("exec:draft"))
async def submission_draft_action(callback: CallbackQuery, state: FSMContext) -> None:
    uid = callback.from_user.id
    if not is_executor(uid) or await state.get_state() != WorkSubmission.collecting.state:
        return await callback.answer("Откройте сдачу работы заново", show_alert=True)
    parts = (callback.data or "").split(":")
    action = parts[1] if len(parts) > 2 else ""
    async with _submission_locks.setdefault(uid, asyncio.Lock()):
        data = await state.get_data()
        order = _executor_order(uid, data.get("submission_order", ""))
        if not order or order.status != "in_progress" or parts[-1] != _draft_token(data):
            return await callback.answer("Черновик изменился. Откройте проверку заново.", show_alert=True)
        if action == "draftdel" and len(parts) == 4 and parts[2].isdigit():
            files = list(data.get("submission_files", [])); index = int(parts[2])
            if index >= len(files): return await callback.answer("Файл не найден", show_alert=True)
            files.pop(index)
            await state.update_data(submission_files=files)
            store.executor_submission_drafts[order.id] = {"files": files, "comment": data.get("submission_comment", "")}
            store.save()
            data = await state.get_data(); text, kb = _submission_preview(data)
            await callback.answer("Файл удалён")
            return await callback.message.edit_text(text, reply_markup=kb)
        if action == "draftcomment":
            await state.update_data(submission_edit_comment=True)
            await callback.answer()
            return await callback.message.answer("Отправьте новый комментарий текстом. Чтобы убрать его, отправьте: -")
        if action != "draftsend": return await callback.answer("Действие недоступно", show_alert=True)
        row, err = store.submit_executor_work(order.id, uid, data.get("submission_files", []), data.get("submission_comment", ""))
        if not row: return await callback.answer(err or "Не удалось передать работу", show_alert=True)
        store.executor_submission_drafts.pop(order.id, None); store.save(); await state.clear()
    from bot.executor_notify import active_executor_sessions, retry_work_notifications
    active_executor_sessions.discard(uid)
    await callback.answer("Работа передана")
    await callback.message.answer(f"✅ Версия {row['version']} передана на проверку.", reply_markup=main_menu_for_user(uid))
    await retry_work_notifications(callback.bot, data_store=store)


@router.message(WorkSubmission.collecting, F.media_group_id)
async def collect_submission_album(message: Message, state: FSMContext) -> None:
    from bot.media_group_buffer import schedule_media_group
    uid = _executor_id(message)
    data = await state.get_data()
    order_id = data.get("submission_order", "")

    async def collect(batch: list[Message]) -> None:
        if uid is None or await state.get_state() != WorkSubmission.collecting.state:
            await batch[-1].answer("Сдача больше не открыта. Выберите заказ и приложите файлы снова.")
            return
        async with _submission_locks.setdefault(uid, asyncio.Lock()):
            current = await state.get_data()
            order = _executor_order(uid, order_id)
            if not order or order.status != "in_progress" or current.get("submission_order") != order_id:
                await batch[-1].answer("Сдача больше недоступна.")
                return
            files = current.get("submission_files", [])
            comment = current.get("submission_comment", "")
            added = 0
            for item in batch:
                if not await _check_send(item, uid):
                    continue
                if len(files) >= 10:
                    break
                if item.document:
                    file = {"file_id": item.document.file_id, "name": item.document.file_name or "файл", "kind": "document", "size": getattr(item.document, "file_size", None), "mime": getattr(item.document, "mime_type", None)}
                elif item.photo:
                    file = {"file_id": item.photo[-1].file_id, "name": "Фото.jpg", "kind": "photo", "size": getattr(item.photo[-1], "file_size", None), "mime": "image/jpeg"}
                else:
                    continue
                files.append(file)
                added += 1
                if item.caption:
                    comment = (comment + "\n" + item.caption.strip()).strip()[:4000]
            store.executor_submission_drafts[order_id] = {"files": files, "comment": comment}
            store.save()
            await state.update_data(submission_files=files, submission_comment=comment)
        skipped = len(batch) - added
        extra = f" Не добавлено: {skipped} (максимум 10 файлов)." if skipped else ""
        await batch[-1].answer(f"Добавлено файлов: {added}, всего: {len(files)}.{extra} Нажмите «Передать на проверку».")
    schedule_media_group(message, collect)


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
        if data.get("submission_edit_comment"):
            if not message.text:
                return await message.answer("Отправьте комментарий текстом или знак - для удаления.")
            comment = "" if message.text.strip() == "-" else message.text.strip()[:4000]
            store.executor_submission_drafts[order.id] = {"files": files, "comment": comment}
            store.save()
            await state.update_data(submission_comment=comment, submission_edit_comment=False)
            text, kb = _submission_preview(await state.get_data())
            return await message.answer(text, reply_markup=kb)
        item = None
        if message.document:
            item = {"file_id": message.document.file_id, "name": message.document.file_name or "файл", "kind": "document", "size": getattr(message.document, "file_size", None), "mime": getattr(message.document, "mime_type", None)}
        elif message.photo:
            item = {"file_id": message.photo[-1].file_id, "name": "Фото.jpg", "kind": "photo", "size": getattr(message.photo[-1], "file_size", None), "mime": "image/jpeg"}
        if item and not await _check_send(message, uid):
            return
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
        store.executor_submission_drafts[order.id] = {"files": files, "comment": comment}
        store.save()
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
    if not is_executor(uid) or not order or order.executor_telegram_id != uid or order.status in store._TERMINAL_ORDER_STATUSES:
        await callback.answer("Чат недоступен", show_alert=True)
        return
    await state.set_state(ExecutorChat.active)
    from bot.executor_notify import active_executor_sessions
    active_executor_sessions.add(uid)
    await state.update_data(executor_order_id=order.id)
    await callback.answer()
    await callback.message.answer(f"Чат с менеджером по заказу {order.id[:8]}. Отправьте сообщение или файл.",
                                  reply_markup=customer_chat_room_kb())
    panel = await _show_executor_history(callback, order, 0)
    if panel:
        await state.update_data(executor_panel_id=panel.message_id)


async def _show_executor_history(event: CallbackQuery | Message, order, page: int, *, edit: bool = False) -> Message | bool | None:
    from bot.executor_dialogue import history_page
    from bot.executor_notify import notify_executor_messages

    uid = event.from_user.id
    message = event if isinstance(event, Message) else event.message
    text, keyboard, rows = history_page(order, store.executor_conversation_for(order.id, uid), page)
    is_notice = bool(order.executor_notice_message_id and getattr(message, "message_id", None) == order.executor_notice_message_id)
    if edit and not is_notice:
        panel = await message.edit_text(text, reply_markup=keyboard)
    else:
        panel = await message.answer(text, reply_markup=keyboard)
    shown = {r["id"] for r in rows if (r.get("sender") == "manager" or r.get("executor_attention")) and r.get("id")}
    store.mark_executor_messages_read(uid, order.id, shown)
    remaining = store.executor_unread_messages(uid, order.id)
    if not remaining and order.executor_notice_message_id:
        try:
            await event.bot.delete_message(uid, order.executor_notice_message_id)
        except Exception:
            log.debug("Executor notice could not be removed", exc_info=True)
        order.executor_notice_message_id = None
        store.save()
    elif remaining:
        remaining[-1]["executor_notified"] = False
        store.save()
        await notify_executor_messages(event.bot, uid)
    return panel


@router.callback_query(F.data.startswith("exec:hist:"))
async def executor_history_page(callback: CallbackQuery) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 4 or not parts[3].isdigit():
        await callback.answer("Страница недоступна", show_alert=True)
        return
    order = _executor_order(callback.from_user.id, parts[2], include_closed=True)
    if not order:
        await callback.answer("Заказ недоступен", show_alert=True)
        return
    await callback.answer()
    await _show_executor_history(callback, order, int(parts[3]), edit=True)


@router.callback_query(F.data.startswith("exec:file:"))
async def executor_history_file(callback: CallbackQuery) -> None:
    row_id = (callback.data or "").split(":", 2)[-1]
    row = next((r for r in store.executor_messages if r.get("id") == row_id), None)
    order = _executor_order(callback.from_user.id, (row or {}).get("order_id", ""), include_closed=True)
    attachment = (row or {}).get("attachment") or {}
    if not order or (row or {}).get("assignment_version", 0) != order.assignment_version or not attachment.get("file_id"):
        await callback.answer("Файл недоступен", show_alert=True)
        return
    await callback.answer()
    if attachment.get("kind") == "photo":
        await callback.bot.send_photo(callback.from_user.id, attachment["file_id"])
    else:
        await callback.bot.send_document(callback.from_user.id, attachment["file_id"])


@router.callback_query(F.data.startswith("exec:full:"))
async def executor_full_message(callback: CallbackQuery) -> None:
    row_id = (callback.data or "").split(":", 2)[-1]
    row = next((r for r in store.executor_messages if r.get("id") == row_id), None)
    order = _executor_order(callback.from_user.id, (row or {}).get("order_id", ""), include_closed=True)
    if not row or not order or row.get("assignment_version", 0) != order.assignment_version:
        await callback.answer("Сообщение недоступно", show_alert=True)
        return
    await callback.answer()
    await callback.message.answer(escape_html((row.get("text") or "")[:4000]) or "Вложение")


@router.message(ExecutorChat.active, F.text.in_({"Завершить переписку", "🏁 Выйти из диалога", "🏁 Закрыть чат"}))
async def exit_executor_chat(message: Message, state: FSMContext) -> None:
    await state.clear()
    from bot.executor_notify import active_executor_sessions
    active_executor_sessions.discard(message.from_user.id)
    await message.answer("Диалог завершён.", reply_markup=main_menu_for_user(message.from_user.id))


@router.message(ExecutorChat.active, F.text == "История переписки")
async def executor_chat_history(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    order = _executor_order(message.from_user.id, data.get("executor_order_id", ""))
    if not order:
        await exit_executor_chat(message, state)
        return
    panel = await _show_executor_history(message, order, 0)
    if isinstance(panel, Message):
        await state.update_data(executor_panel_id=panel.message_id)


@router.message(ExecutorChat.active, F.media_group_id)
async def executor_album(message: Message, state: FSMContext) -> None:
    from bot.media_group_buffer import schedule_media_group
    uid = _executor_id(message)
    data = await state.get_data()
    order_id = data.get("executor_order_id", "")

    async def deliver(batch: list[Message]) -> None:
        order = _executor_order(uid, order_id) if uid is not None else None
        if not order:
            await batch[-1].answer("Заказ недоступен. Альбом не отправлен.")
            return
        count = 0
        for item in batch[:10]:
            if not await _check_send(item, uid):
                continue
            attachment = None
            if item.document:
                attachment = {"file_id": item.document.file_id, "name": item.document.file_name or "файл", "kind": "document"}
            elif item.photo:
                attachment = {"file_id": item.photo[-1].file_id, "name": "Фото.jpg", "kind": "photo"}
            if not attachment:
                continue
            row = store.add_executor_message(order.id, "executor", uid, (item.caption or "").strip(), attachment)
            row["telegram_message_id"] = item.message_id
            row["media_group_id"] = item.media_group_id
            count += 1
        store.save()
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="📤 Сдать работу", callback_data=f"exec:submit:{order.id}")]]) if order.status == "in_progress" else None
        await batch[-1].answer(f"✓ В чат менеджеру отправлено файлов: {count}. Работа ещё не сдана на проверку.", reply_markup=kb)
        if count:
            from bot.executor_notify import retry_manager_notifications
            await retry_manager_notifications(batch[-1].bot, data_store=store)
    schedule_media_group(message, deliver)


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
    if not await _check_send(message, uid):
        return
    replied = _reply_target(message, order.id)
    row = store.add_executor_message(order.id, "executor", uid, text, attachment, reply_to_msg_id=replied.get("id") if replied else None)
    row["telegram_message_id"] = message.message_id
    store.save()
    panel_id = data.get("executor_panel_id")
    if panel_id:
        from bot.executor_dialogue import history_page
        text, keyboard, _ = history_page(order, store.executor_conversation_for(order.id, uid), 0)
        try:
            await message.bot.edit_message_text(text, chat_id=uid, message_id=panel_id, reply_markup=keyboard)
        except Exception:
            log.debug("Executor panel could not be updated", exc_info=True)
    else:
        await message.answer("✓ Сообщение сохранено для менеджера.")
    if attachment:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="📤 Сдать работу", callback_data=f"exec:submit:{order.id}")]]) if order.status == "in_progress" else None
        await message.answer("📎 Файл отправлен менеджеру в чат. Работа ещё не сдана на проверку.", reply_markup=kb)
    from bot.executor_notify import retry_manager_notifications
    await retry_manager_notifications(message.bot, data_store=store)


@router.message(F.reply_to_message, F.func(lambda m: _reply_target(m) is not None))
async def executor_reply_from_message(message: Message, state: FSMContext) -> None:
    target = _reply_target(message)
    if not target:
        return
    await state.set_state(ExecutorChat.active)
    await state.update_data(executor_order_id=target["order_id"])
    from bot.executor_notify import active_executor_sessions
    active_executor_sessions.add(message.from_user.id)
    await message.answer("Диалог открыт. Для выхода нажмите кнопку ниже.", reply_markup=customer_chat_room_kb())
    await executor_chat_message(message, state)
