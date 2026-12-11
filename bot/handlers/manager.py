import logging

from fastapi import HTTPException
from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, Message, ReplyKeyboardMarkup, WebAppInfo

log = logging.getLogger("manager")

from bot.formatting import escape_html, short_time, status_label
from bot.keyboards import (
    main_menu_kb,
    manager_chat_room_kb,
    manager_payment_decided_kb,
)
from bot.forum_topics import (
    delete_forum_topic,
    forum_topic_linked,
    notify_inbox_application_claimed,
    on_application_terminal,
    open_forum_topic,
    post_application_opened,
    send_to_forum,
    topic_is_open,
)
from bot.manager_chat import deliver_to_customer, send_full_history
from bot.states import ManagerAdminMessage, ManagerChatRoom, ManagerQuote, ManagerReply
from bot.storage import store, utc_now_iso
from bot.ui_compact import (
    application_screen,
    in_progress_keyboard,
    in_progress_screen,
    manager_app_kb,
    new_pool_keyboard,
    new_pool_screen,
)
from bot.config import settings
from bot.webapp_auth import is_manager as user_is_manager

router = Router(name="manager")

_MGR_MENU = frozenset(
    {
        "Новые заявки",
        "Заявки в работе",
        "Мои задачи",
        "Написать администратору",
        "Моя смена",
        "Сменить роль",
        # старые подписи кнопок (до обновления меню)
        "Очередь задач",
        "Все активные",
        "Активные заявки",
        "Заявки на котировку",
    }
)
_ROOM_BLOCKED = _MGR_MENU


async def _enter_chat_room(
    target: Message, state: FSMContext, app, *, manager_id: int | None = None
) -> None:
    if manager_id is not None:
        ok, tip = store.manager_may_act_on_application(app.id, manager_id)
        if not ok:
            await target.answer(tip)
            return
    await state.set_state(ManagerChatRoom.active)
    await state.update_data(app_id=app.id, customer_id=app.customer_telegram_id)
    await target.answer(
        application_screen(app.id, mode="chat"),
        reply_markup=manager_app_kb(
            app.id, in_chat=True, manager_id=manager_id
        ),
    )
    await target.answer(
        "Пишите сообщения клиенту в поле ввода.",
        reply_markup=manager_chat_room_kb(),
    )


def _is_manager(user_id: int) -> bool:
    return user_is_manager(user_id)


async def send_new_pool(message: Message) -> None:
    apps = store.manager_new_pool_applications()
    text = new_pool_screen(apps)
    kb = new_pool_keyboard(apps) if apps else None
    await message.answer(
        text,
        reply_markup=kb or main_menu_kb("manager"),
    )


async def send_in_progress(message: Message, *, manager_id: int) -> None:
    items = store.manager_in_progress_items(manager_id)
    text = in_progress_screen(items)
    kb = in_progress_keyboard(items) if items else None
    await message.answer(
        text,
        reply_markup=kb or main_menu_kb("manager"),
    )


@router.message(Command("clearorphans"))
async def cmd_clear_orphans(message: Message) -> None:
    if not _is_manager(message.from_user.id):  # type: ignore[union-attr]
        return
    n = store.purge_orphan_inbox_messages()
    if n:
        await message.answer(
            f"Удалено висячих сообщений из журнала: <b>{n}</b>. "
            "Обновите «Новые заявки».",
            reply_markup=main_menu_kb("manager"),
        )
    else:
        await message.answer(
            "Висячих сообщений не было.",
            reply_markup=main_menu_kb("manager"),
        )


@router.message(F.text.in_({"Новые заявки", "Очередь задач"}))
async def new_pool(message: Message) -> None:
    if not _is_manager(message.from_user.id):  # type: ignore[union-attr]
        await message.answer("Доступно менеджеру. «Сменить роль» → Менеджер.")
        return
    await send_new_pool(message)


@router.message(F.text == "Заявки в работе")
async def in_progress(message: Message) -> None:
    if not _is_manager(message.from_user.id):  # type: ignore[union-attr]
        await message.answer("Доступно менеджеру. «Сменить роль» → Менеджер.")
        return
    await send_in_progress(message, manager_id=message.from_user.id)  # type: ignore[union-attr]


@router.message(F.text == "Мои задачи")
async def my_tasks(message: Message) -> None:
    uid = message.from_user.id  # type: ignore[union-attr]
    if not _is_manager(uid):
        await message.answer("Доступно менеджеру. «Сменить роль» → Менеджер.")
        return
    from bot.work_tasks import TASK_LABEL

    items = [
        item
        for item in store.queue_items()
        if item.get("claimed_by") == uid
    ]
    lines = ["<b>Мои задачи</b>", f"Открытых: <b>{len(items)}</b>"]
    buttons: list[list[InlineKeyboardButton]] = []
    for index, item in enumerate(items[:15], start=1):
        if item.get("kind") != "application":
            continue
        badges = ", ".join(TASK_LABEL.get(code, code) for code in item.get("task_types") or [])
        lines.append(
            f"{index}. {escape_html(item.get('work_type') or 'Заявка')}: "
            f"{escape_html(item.get('topic') or 'без темы')} — {escape_html(badges or 'задача')}"
        )
        app_id = item["application_id"]
        buttons.append([
            InlineKeyboardButton(
                text=f"{index}. {item.get('topic') or app_id[:8]}"[:60],
                callback_data=f"mgr:open:{app_id[:8]}",
            )
        ])
    if not buttons:
        lines.append("Задач нет. «Новые заявки» — свободная очередь.")
    await message.answer(
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons) if buttons else main_menu_kb("manager"),
    )


@router.message(F.text == "Написать администратору")
async def admin_message_start(message: Message, state: FSMContext) -> None:
    if not _is_manager(message.from_user.id):  # type: ignore[union-attr]
        await message.answer("Доступно менеджеру. «Сменить роль» → Менеджер.")
        return
    await state.set_state(ManagerAdminMessage.text)
    await message.answer(
        "Напишите сообщение администратору одним текстом. "
        "Оно появится в рабочей переписке и не раскрывает контакты сторон.",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="Отмена")]], resize_keyboard=True
        ),
    )


@router.message(ManagerAdminMessage.text)
async def admin_message_send(message: Message, state: FSMContext) -> None:
    uid = message.from_user.id  # type: ignore[union-attr]
    text = (message.text or "").strip()
    if text == "Отмена":
        await state.clear()
        await message.answer("Отменено.", reply_markup=main_menu_kb("manager"))
        return
    if text in _MGR_MENU or text.startswith(("📱", "🛡")):
        await state.clear()
        await message.answer(
            "Сообщение не отправлено. Меню восстановлено.",
            reply_markup=main_menu_kb("manager"),
        )
        return
    if not text:
        await message.answer("Введите текст сообщения или нажмите «Отмена».")
        return
    if len(text) > 4000:
        await message.answer("Сообщение слишком длинное. Сократите до 4000 символов.")
        return
    from uuid import uuid4

    from bot.manager_workspace_api import workspace

    data = workspace(uid)
    data.setdefault("messages", []).append(
        {
            "id": uuid4().hex,
            "sender": uid,
            "text": f"Сообщение администратору\n{text}",
            "order": "",
            "files": [],
            "read": False,
            "time": utc_now_iso(),
        }
    )
    store.save()
    await state.clear()
    await message.answer(
        "Сообщение передано администратору.",
        reply_markup=main_menu_kb("manager"),
    )


@router.callback_query(F.data == "mgr:newpool")
async def new_pool_cb(callback: CallbackQuery) -> None:
    if not _is_manager(callback.from_user.id):
        await callback.answer("Только менеджер", show_alert=True)
        return
    await callback.answer()
    await send_new_pool(callback.message)  # type: ignore[arg-type]


@router.callback_query(F.data == "mgr:mywork")
async def in_progress_cb(callback: CallbackQuery) -> None:
    if not _is_manager(callback.from_user.id):
        await callback.answer("Только менеджер", show_alert=True)
        return
    await callback.answer()
    await send_in_progress(
        callback.message, manager_id=callback.from_user.id  # type: ignore[arg-type]
    )


@router.callback_query(F.data == "mgr:queue")
async def queue_cb_legacy(callback: CallbackQuery) -> None:
    """Старые inline «Обновить» / «← Очередь»."""
    if not _is_manager(callback.from_user.id):
        await callback.answer("Только менеджер", show_alert=True)
        return
    await callback.answer()
    await send_new_pool(callback.message)  # type: ignore[arg-type]


@router.callback_query(F.data == "mgr:close")
async def chat_close_cb(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_manager(callback.from_user.id):
        await callback.answer("Только менеджер", show_alert=True)
        return
    await state.clear()
    await callback.answer("Чат закрыт")
    await callback.message.answer("Меню:", reply_markup=main_menu_kb("manager"))  # type: ignore[union-attr]


@router.message(F.text == "🛡 Админ-панель")
async def mgr_admin_panel_hint(message: Message) -> None:
    from bot.webapp_auth import is_administration

    uid = message.from_user.id  # type: ignore[union-attr]
    if not is_administration(uid):
        return
    pub = (settings.webapp_public_url or "").strip().rstrip("/")
    if pub:
        await message.answer(
            "Административная панель V1.1:",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="🛡 Открыть админ-панель", web_app=WebAppInfo(url=pub + "/admin"))]
                ]
            ),
        )
        return
    await message.answer("Задайте WEBAPP_PUBLIC_URL в .env для Mini App.")


@router.message(F.text == "👑 Кабинет владельца")
async def owner_panel_hint(message: Message) -> None:
    from bot.staff_access import is_owner

    if not is_owner(message.from_user.id):  # type: ignore[union-attr]
        return
    pub = (settings.webapp_public_url or "").strip().rstrip("/")
    if pub:
        await message.answer(
            "Кабинет владельца V1.1:",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[
                    InlineKeyboardButton(text="👑 Открыть кабинет", web_app=WebAppInfo(url=pub + "/owner"))
                ]]
            ),
        )
        return
    await message.answer("Задайте WEBAPP_PUBLIC_URL в .env для Mini App.")


@router.message(F.text == "📱 Панель")
async def mgr_webapp_panel_hint(message: Message) -> None:
    if not _is_manager(message.from_user.id):  # type: ignore[union-attr]
        return
    pub = (settings.webapp_public_url or "").strip().rstrip("/")
    if pub:
        await message.answer(
            "Откройте панель кнопкой под этим сообщением:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="📱 Открыть панель", web_app=WebAppInfo(url=pub))
            ]]),
        )
        return
    await message.answer(
        "<b>Mini App не подключён</b>\n"
        f"1) API уже на <code>http://{settings.webapp_host}:{settings.webapp_port}</code>\n"
        "2) Туннель: <code>cloudflared tunnel --url http://127.0.0.1:"
        f"{settings.webapp_port}</code>\n"
        "3) В <code>.env</code>: <code>WEBAPP_PUBLIC_URL=https://…</code> (HTTPS, без /)\n"
        "4) Перезапуск <code>python -m bot</code>",
    )


@router.message(
    F.text.in_({"Все активные", "Активные заявки", "Заявки на котировку"})
)
async def active_apps_legacy(message: Message) -> None:
    if not _is_manager(message.from_user.id):  # type: ignore[union-attr]
        return
    await message.answer(
        "Общий список «Все активные» больше не используется.\n"
        "«Новые заявки» — общий пул; «Заявки в работе» — только ваши.",
        reply_markup=main_menu_kb("manager"),
    )


@router.callback_query(F.data.startswith("mgr:open:"))
async def open_app(callback: CallbackQuery) -> None:
    if not _is_manager(callback.from_user.id):
        await callback.answer("Только менеджер", show_alert=True)
        return
    prefix = callback.data.split(":", 2)[2]
    app = store.find_by_id_prefix(prefix)
    if not app:
        await callback.answer("Не найдено", show_alert=True)
        return
    await callback.answer()
    uid = callback.from_user.id
    await callback.message.answer(  # type: ignore[union-attr]
        application_screen(app.id, mode="view"),
        reply_markup=manager_app_kb(app.id, in_chat=False, manager_id=uid),
    )


@router.callback_query(F.data.startswith("mgr:claim:"))
async def claim_application_cb(callback: CallbackQuery) -> None:
    if not _is_manager(callback.from_user.id):
        await callback.answer("Только менеджер", show_alert=True)
        return
    prefix = callback.data.split(":", 2)[2]
    app = store.find_by_id_prefix(prefix)
    if not app:
        await callback.answer("Не найдено", show_alert=True)
        return
    owner = store.application_claimed_by(app.id)
    if owner == callback.from_user.id:
        await callback.answer("Вы уже ведёте эту заявку")
        return
    ok, err = store.claim_application(app.id, callback.from_user.id)
    if not ok:
        if err == "TASK_ALREADY_CLAIMED":
            who = store.application_claimed_by(app.id)
            await callback.answer(
                f"Заявку взял менеджер tg:{who}", show_alert=True
            )
        elif err == "NOT_FOUND":
            await callback.answer("Нет задач в очереди по заявке", show_alert=True)
        else:
            await callback.answer("Не удалось взять", show_alert=True)
        return
    try:
        await notify_inbox_application_claimed(
            callback.bot, app, callback.from_user.id
        )
    except Exception:
        log.exception("notify inbox claimed app=%s", app.id[:8])
    await callback.answer("Взято в работу")
    await callback.message.answer(  # type: ignore[union-attr]
        application_screen(app.id, mode="view"),
        reply_markup=manager_app_kb(
            app.id, in_chat=False, manager_id=callback.from_user.id
        ),
    )


@router.callback_query(F.data.startswith("mgr:busy:"))
async def busy_application_cb(callback: CallbackQuery) -> None:
    if not _is_manager(callback.from_user.id):
        await callback.answer("Только менеджер", show_alert=True)
        return
    prefix = callback.data.split(":", 2)[2]
    app = store.find_by_id_prefix(prefix)
    who = store.application_claimed_by(app.id) if app else None
    await callback.answer(
        f"Заявка закреплена за tg:{who or '?'}" if who else "Заявка свободна",
        show_alert=True,
    )


@router.callback_query(F.data.startswith("mgr:enter:"))
async def enter_chat(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_manager(callback.from_user.id):
        await callback.answer("Только менеджер", show_alert=True)
        return
    prefix = callback.data.split(":", 2)[2]
    app = store.find_by_id_prefix(prefix)
    if not app:
        await callback.answer("Не найдено", show_alert=True)
        return
    await callback.answer()
    await _enter_chat_room(
        callback.message, state, app, manager_id=callback.from_user.id
    )  # type: ignore[arg-type]


@router.callback_query(F.data.startswith("mgr:topic:"))
async def open_forum_topic_cb(callback: CallbackQuery) -> None:
    if not _is_manager(callback.from_user.id):
        await callback.answer("Только менеджер", show_alert=True)
        return
    prefix = callback.data.split(":", 2)[2]
    app = store.find_by_id_prefix(prefix)
    if not app:
        await callback.answer("Не найдено", show_alert=True)
        return
    ok, tip = store.manager_may_act_on_application(
        app.id, callback.from_user.id
    )
    if not ok:
        await callback.answer(tip, show_alert=True)
        return
    if forum_topic_linked(app) and app.forum_topic_closed:
        await callback.answer(
            "Тема закрыта. Удалить — «🗑 Удалить тему»; "
            "в группе можно «Возобновить» вручную.",
            show_alert=True,
        )
        return
    had_topic = topic_is_open(app)
    ok = await open_forum_topic(callback.bot, app)
    if not ok or not topic_is_open(app):
        await callback.answer(
            "Не удалось создать тему. Проверьте MANAGER_FORUM_CHAT_ID и права бота.",
            show_alert=True,
        )
        return
    if not had_topic:
        await post_application_opened(callback.bot, app)
        for row in store.conversation_for_application(app.id, limit=8):
            who = "Клиент" if row.get("who") == "client" else "Менеджер"
            await send_to_forum(
                callback.bot,
                app,
                f"<i>↩ {who}</i>: {escape_html((row.get('text') or '')[:500])}",
            )
        await callback.answer("Тема создана")
    else:
        await callback.answer("Тема уже открыта")
    await callback.message.answer(  # type: ignore[union-attr]
        application_screen(app.id),
        reply_markup=manager_app_kb(
            app.id, in_chat=False, manager_id=callback.from_user.id
        ),
    )


async def _terminalize_from_callback(
    callback: CallbackQuery,
    state: FSMContext,
    *,
    prefix: str,
    terminal_status: str,
) -> None:
    if not _is_manager(callback.from_user.id):
        await callback.answer("Только менеджер", show_alert=True)
        return
    app = store.find_by_id_prefix(prefix)
    if not app:
        await callback.answer("Не найдено", show_alert=True)
        return
    ok, tip = store.manager_may_act_on_application(app.id, callback.from_user.id)
    if not ok:
        await callback.answer(tip, show_alert=True)
        return
    updated, err = store.terminalize_application(app.id, status=terminal_status)
    if not updated:
        await callback.answer(err or "Ошибка", show_alert=True)
        return
    try:
        await on_application_terminal(
            callback.bot, updated, manager_id=callback.from_user.id
        )
    except Exception:
        log.exception("terminal app forum/inbox app=%s", app.id[:8])
    await state.clear()
    if terminal_status == "closed":
        answer = "Заявка завершена"
        body = (
            f"✅ Заявка <code>{updated.id[:8]}</code> выполнена и закрыта.\n"
            f"<i>Тема в группе: префикс «закрыта ·». "
            f"Удалить из списка — «🗑 Удалить тему» в карточке.</i>"
        )
    else:
        answer = "Отказ оформлен"
        body = (
            f"🚫 Заявка <code>{updated.id[:8]}</code> отменена (отказ).\n"
            f"<i>Тема в группе закрыта; у заказчика — в «Закрытые».</i>"
        )
    await callback.answer(answer)
    await callback.message.answer(  # type: ignore[union-attr]
        body,
        reply_markup=main_menu_kb("manager"),
    )


@router.callback_query(F.data.startswith("mgr:completeapp:"))
async def complete_application_cb(callback: CallbackQuery, state: FSMContext) -> None:
    prefix = (callback.data or "").split(":", 2)[2]
    await _terminalize_from_callback(
        callback, state, prefix=prefix, terminal_status="closed"
    )


@router.callback_query(F.data.startswith("mgr:refuseapp:"))
async def refuse_application_cb(callback: CallbackQuery, state: FSMContext) -> None:
    prefix = (callback.data or "").split(":", 2)[2]
    await _terminalize_from_callback(
        callback, state, prefix=prefix, terminal_status="cancelled"
    )


@router.callback_query(F.data.startswith("mgr:closeapp:"))
async def close_application_legacy_cb(callback: CallbackQuery, state: FSMContext) -> None:
    """Старый callback «Закрыть» — перенаправляем по статусу."""
    prefix = (callback.data or "").split(":", 2)[2]
    app = store.find_by_id_prefix(prefix)
    if not app:
        await callback.answer("Не найдено", show_alert=True)
        return
    if app.status in store._MANAGER_MAY_COMPLETE_STATUSES:
        await _terminalize_from_callback(
            callback, state, prefix=prefix, terminal_status="closed"
        )
    elif app.status in store._MANAGER_MAY_REFUSE_STATUSES:
        await _terminalize_from_callback(
            callback, state, prefix=prefix, terminal_status="cancelled"
        )
    else:
        await callback.answer(
            "Для этой заявки нет доступного завершения. "
            "«Завершить» — в работе; «Отказ» — ждёт цену или оплату.",
            show_alert=True,
        )


@router.callback_query(F.data.startswith("mgr:delforum:"))
async def delete_forum_topic_confirm(callback: CallbackQuery) -> None:
    if not _is_manager(callback.from_user.id):
        await callback.answer("Только менеджер", show_alert=True)
        return
    data = callback.data or ""
    if data.startswith("mgr:delforum:ok:"):
        prefix = data.split(":", 3)[3]
        app = store.find_by_id_prefix(prefix)
        if not app or not forum_topic_linked(app):
            await callback.answer("Тема не найдена", show_alert=True)
            return
        ok, err = await delete_forum_topic(callback.bot, app)
        if not ok:
            await callback.answer(err or "Не удалось удалить", show_alert=True)
            return
        await callback.answer("Тема удалена из группы")
        await callback.message.edit_text(  # type: ignore[union-attr]
            f"🗑 Тема заявки <code>{app.id[:8]}</code> удалена в Telegram.\n"
            f"<i>Переписка в боте: «📜 История» / журнал в store.</i>",
            reply_markup=manager_app_kb(
                app.id,
                in_chat=False,
                manager_id=callback.from_user.id,
            ),
        )
        return
    if data.startswith("mgr:delforum:no:"):
        await callback.answer("Отменено")
        return
    prefix = data.removeprefix("mgr:delforum:")
    app = store.find_by_id_prefix(prefix)
    if not app or not forum_topic_linked(app):
        await callback.answer("Нет привязанной темы", show_alert=True)
        return
    await callback.answer()
    p = app.id[:8]
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Да, удалить тему",
                    callback_data=f"mgr:delforum:ok:{p}",
                ),
                InlineKeyboardButton(
                    text="Отмена",
                    callback_data=f"mgr:delforum:no:{p}",
                ),
            ]
        ]
    )
    await callback.message.answer(  # type: ignore[union-attr]
        f"🗑 <b>Удалить тему</b> <code>{p}</code> в супергруппе?\n\n"
        f"В Telegram <b>история темы станет недоступна</b> (сообщения в списке тем пропадут).\n"
        f"В боте останется журнал: кнопка <b>«📜 История»</b> и <code>store.json</code>.",
        reply_markup=kb,
    )


@router.callback_query(F.data.startswith("mgr:history:"))
async def history_cb(callback: CallbackQuery) -> None:
    if not _is_manager(callback.from_user.id):
        await callback.answer("Только менеджер", show_alert=True)
        return
    prefix = callback.data.split(":", 2)[2]
    app = store.find_by_id_prefix(prefix)
    if not app:
        await callback.answer("Не найдено", show_alert=True)
        return
    await callback.answer()
    await send_full_history(callback.message, app.id)  # type: ignore[arg-type]


@router.callback_query(F.data.startswith("mgr:replyc:"))
async def reply_start_by_customer(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_manager(callback.from_user.id):
        await callback.answer("Только менеджер", show_alert=True)
        return
    customer_id = int(callback.data.split(":", 2)[2])
    apps = store.active_customer_applications(customer_id)
    if not apps:
        await callback.answer("Нет активных заявок у клиента", show_alert=True)
        return
    if len(apps) == 1:
        await callback.answer()
        await _enter_chat_room(
            callback.message, state, apps[0], manager_id=callback.from_user.id
        )  # type: ignore[arg-type]
        return
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"{a.work_type_name}: {a.topic[:35]}…",
                    callback_data=f"mgr:enter:{a.id[:8]}",
                )
            ]
            for a in sorted(apps, key=lambda x: x.created_at, reverse=True)[:8]
        ]
    )
    await callback.message.answer(  # type: ignore[union-attr]
        "Сообщение без заявки — выберите заявку:",
        reply_markup=kb,
    )
    await callback.answer()


@router.callback_query(F.data.startswith("mgr:reply:"))
async def reply_start(callback: CallbackQuery, state: FSMContext) -> None:
    prefix = callback.data.split(":", 2)[2]
    app = store.find_by_id_prefix(prefix)
    if not app:
        await callback.answer("Заявка не найдена", show_alert=True)
        return
    await callback.answer()
    await _enter_chat_room(
        callback.message, state, app, manager_id=callback.from_user.id
    )  # type: ignore[arg-type]


@router.message(ManagerReply.text)
async def reply_send_legacy(message: Message, state: FSMContext) -> None:
    if not _is_manager(message.from_user.id):  # type: ignore[union-attr]
        return
    data = await state.get_data()
    text = (message.text or "").strip()
    if not text:
        await message.answer("Пустое сообщение. /cancel")
        return
    ok_act, tip = store.manager_may_act_on_application(
        data["app_id"], message.from_user.id  # type: ignore[union-attr]
    )
    if not ok_act:
        await message.answer(tip)
        return
    ok, _pushed = await deliver_to_customer(
        message.bot,
        application_id=data["app_id"],
        customer_id=int(data["customer_id"]),
        manager_id=message.from_user.id,  # type: ignore[union-attr]
        text=text,
    )
    await state.clear()
    await message.answer("Отправлено." if ok else "Сохранено.")


async def _refresh_payment_action_message(
    callback: CallbackQuery,
    app,
    *,
    manager_id: int,
    decision: str,
) -> bool:
    message = callback.message
    if not message:
        return False
    try:
        if message.photo or message.document:
            caption = (
                f"🧾 <b>Чек оплаты</b> · <code>{app.id[:8]}</code>\n"
                f"{escape_html(app.work_type_name)} — {escape_html(app.topic[:50])}\n"
                f"Клиент tg:<code>{app.customer_telegram_id}</code>\n\n"
                f"{decision}\n"
                f"Менеджер tg:<code>{manager_id}</code>"
            )
            await message.edit_caption(
                caption=caption,
                reply_markup=manager_payment_decided_kb(app.id),
            )
            return True
        if message.text:
            await message.edit_text(
                application_screen(app.id),
                reply_markup=manager_app_kb(
                    app.id, in_chat=False, manager_id=manager_id
                ),
            )
            return True
    except TelegramBadRequest:
        return False
    return False


@router.callback_query(F.data.startswith("mgr:payok:"))
async def payment_confirm_cb(callback: CallbackQuery) -> None:
    if not _is_manager(callback.from_user.id):
        await callback.answer("Только менеджер", show_alert=True)
        return
    prefix = callback.data.split(":")[2]
    app = store.find_by_id_prefix(prefix)
    if not app:
        await callback.answer("Не найдено", show_alert=True)
        return
    parts = callback.data.split(":")
    if app.payment_receipt_version:
        version = parts[3] if len(parts) > 3 else ""
        if version != app.payment_receipt_version:
            await callback.answer("Чек изменился. Откройте актуальную карточку оплаты.", show_alert=True)
            return
    ok, tip = store.manager_may_act_on_application(app.id, callback.from_user.id)
    if not ok:
        await callback.answer(tip, show_alert=True)
        return
    from bot.app_locks import application_lock
    from bot.manager_finance_service import payment_payload_for_telegram_confirm, verify_manager_payment

    class _Actor:
        telegram_id = callback.from_user.id

    try:
        async with application_lock(app.id):
            app = store.find_by_id_prefix(prefix)
            if not app:
                await callback.answer("Не найдено", show_alert=True)
                return
            await verify_manager_payment(store, app, _Actor(), payment_payload_for_telegram_confirm(app))
    except HTTPException as exc:
        await callback.answer(str(exc.detail), show_alert=True)
        return
    app = store.find_by_id_prefix(prefix)
    if not app:
        await callback.answer("Не найдено", show_alert=True)
        return
    mid = callback.from_user.id
    await callback.answer("Оплата подтверждена")
    refreshed = await _refresh_payment_action_message(
        callback,
        app,
        manager_id=mid,
        decision="✅ <b>Оплата подтверждена</b>",
    )
    if not refreshed:
        await callback.message.answer(  # type: ignore[union-attr]
            application_screen(app.id),
            reply_markup=manager_app_kb(app.id, in_chat=False, manager_id=mid),
        )


@router.callback_query(F.data.startswith("mgr:payno:"))
async def payment_reject_cb(callback: CallbackQuery) -> None:
    if not _is_manager(callback.from_user.id):
        await callback.answer("Только менеджер", show_alert=True)
        return
    prefix = callback.data.split(":")[2]
    app = store.find_by_id_prefix(prefix)
    if not app:
        await callback.answer("Не найдено", show_alert=True)
        return
    parts = callback.data.split(":")
    if app.payment_receipt_version:
        version = parts[3] if len(parts) > 3 else ""
        if version != app.payment_receipt_version:
            await callback.answer("Чек изменился. Откройте актуальную карточку оплаты.", show_alert=True)
            return
    ok, tip = store.manager_may_act_on_application(app.id, callback.from_user.id)
    if not ok:
        await callback.answer(tip, show_alert=True)
        return
    from bot.app_locks import application_lock
    from bot.manager_finance_service import reject_manager_payment

    class _Actor:
        telegram_id = callback.from_user.id

    try:
        async with application_lock(app.id):
            app = store.find_by_id_prefix(prefix)
            if not app:
                await callback.answer("Не найдено", show_alert=True)
                return
            await reject_manager_payment(
                store,
                app,
                _Actor(),
                {
                    "receiptVersion": app.payment_receipt_version,
                    "reason": "Оплата не подтверждена менеджером",
                },
            )
    except HTTPException as exc:
        await callback.answer(str(exc.detail), show_alert=True)
        return
    app = store.find_by_id_prefix(prefix)
    if not app:
        await callback.answer("Не найдено", show_alert=True)
        return
    await callback.answer("Клиент уведомлён")
    refreshed = await _refresh_payment_action_message(
        callback,
        app,
        manager_id=callback.from_user.id,
        decision="❌ <b>Оплата не подтверждена</b>",
    )
    if not refreshed:
        await callback.message.answer(  # type: ignore[union-attr]
            application_screen(app.id),
            reply_markup=manager_app_kb(
                app.id, in_chat=False, manager_id=callback.from_user.id
            ),
        )


@router.callback_query(F.data.startswith("mgr:quote:"))
async def quote_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_manager(callback.from_user.id):
        await callback.answer("Только менеджер", show_alert=True)
        return
    prefix = callback.data.split(":", 2)[2]
    app = store.find_by_id_prefix(prefix)
    if not app:
        await callback.answer("Заявка не найдена", show_alert=True)
        return
    ok, tip = store.manager_may_act_on_application(app.id, callback.from_user.id)
    if not ok:
        await callback.answer(tip, show_alert=True)
        return
    if app.status not in ("awaiting_price",):
        await callback.answer(
            "Цена уже согласована для этой заявки", show_alert=True
        )
        return
    pub = (settings.webapp_public_url or "").strip()
    if pub:
        await callback.answer(
            "Форму оплаты выставляйте в 📱 Панели → Форма оплаты",
            show_alert=True,
        )
        return
    cur = await state.get_state()
    back_to_chat = cur == ManagerChatRoom.active.state
    await state.set_state(ManagerQuote.price)
    await state.update_data(
        app_id=app.id,
        customer_id=app.customer_telegram_id,
        return_to_chat=back_to_chat,
        payment_stages=None,
    )
    await callback.message.answer(  # type: ignore[union-attr]
        f"💰 <code>{app.id[:8]}</code> · {escape_html(app.work_type_name)}\n"
        "Сумма в рублях (например <code>3000</code>). /cancel"
    )
    await callback.answer()


@router.message(ManagerQuote.price)
async def quote_send(message: Message, state: FSMContext) -> None:
    if not _is_manager(message.from_user.id):  # type: ignore[union-attr]
        return
    raw = (message.text or "").strip().replace(" ", "")
    if not raw.isdigit() or int(raw) <= 0:
        await message.answer("Положительная сумма в рублях, например 3000")
        return
    price = int(raw)
    data = await state.get_data()
    ok, tip = store.manager_may_act_on_application(
        data["app_id"], message.from_user.id  # type: ignore[union-attr]
    )
    if not ok:
        await message.answer(tip)
        return
    cur_app = store.applications.get(data["app_id"])
    if not cur_app or cur_app.status != "awaiting_price":
        await message.answer("Цена уже согласована или статус изменился.")
        await state.clear()
        return
    await state.update_data(price_rub=price)
    if cur_app.work_type_code in ("thesis_higher", "thesis_spo"):
        await state.set_state(ManagerQuote.stages)
        await message.answer("Для оплаты в три этапа отправьте три строки в формате «сумма | описание части». Суммы должны составлять общую цену. Для полной оплаты отправьте 0.")
        return
    await state.set_state(ManagerQuote.requisites)
    await message.answer(
        "Теперь отправьте <b>реквизиты для перевода</b> одним сообщением "
        "(СБП, карта, счёт, комментарий к переводу).\n/cancel — отмена."
    )
    return


@router.message(ManagerQuote.stages)
async def quote_stages(message: Message, state: FSMContext) -> None:
    if not _is_manager(message.from_user.id):
        return
    raw = (message.text or "").strip()
    stages = None
    if raw != "0":
        stages = []
        for line in raw.splitlines():
            amount, separator, description = line.partition("|")
            amount = amount.strip().replace(" ", "")
            if not separator or not amount.isdigit() or int(amount) <= 0 or not description.strip() or len(description.strip()) > 1000:
                await message.answer("Отправьте три строки в формате «сумма | описание части» или 0 для полной оплаты.")
                return
            stages.append({"amount_rub": int(amount), "description": description.strip()})
        data = await state.get_data()
        if len(stages) != 3 or sum(stage["amount_rub"] for stage in stages) != data.get("price_rub"):
            await message.answer("Нужно три части. Сумма платежей должна равняться общей цене.")
            return
    await state.update_data(payment_stages=stages)
    await state.set_state(ManagerQuote.requisites)
    await message.answer("Теперь отправьте реквизиты для перевода одним сообщением. /cancel — отмена.")


@router.message(ManagerQuote.requisites)
async def quote_requisites(message: Message, state: FSMContext) -> None:
    if not _is_manager(message.from_user.id):  # type: ignore[union-attr]
        return
    requisites = (message.text or "").strip()
    if len(requisites) < 3:
        await message.answer("Реквизиты слишком короткие — укажите СБП/карту/счёт.")
        return
    if len(requisites) > 2000:
        await message.answer("Сократите реквизиты до 2000 символов.")
        return
    data = await state.get_data()
    price = int(data.get("price_rub") or 0)
    if price <= 0:
        await state.clear()
        await message.answer("Сессия сброшена — начните ввод цены заново.")
        return
    ok, tip = store.manager_may_act_on_application(
        data["app_id"], message.from_user.id  # type: ignore[union-attr]
    )
    if not ok:
        await message.answer(tip)
        return
    cur_app = store.applications.get(data["app_id"])
    if not cur_app or cur_app.status != "awaiting_price":
        await message.answer("Цена уже согласована или статус изменился.")
        await state.clear()
        return
    app = store.set_quoted(
        data["app_id"], price, payment_requisites=requisites, payment_stages=data.get("payment_stages")
    )
    if not app:
        await state.clear()
        await message.answer("Заявка не найдена")
        return
    customer_id = int(data["customer_id"])
    parts_note = ""
    if app.payment_stages:
        parts_note = "\n" + "\n".join(f"Часть {i + 1}: {s['description']} — {s['amount_rub']} ₽" for i, s in enumerate(app.payment_stages)) + "\nСейчас оплачивается часть 1."
    elif app.parts_count:
        per = price // app.parts_count
        parts_note = f" (~{per} ₽/часть)"
    from bot.customer_payment_webapp import (
        customer_quote_message_html,
        customer_quote_notify_kb,
    )

    text = customer_quote_message_html(app.topic, price, parts_note=parts_note)
    thread_line = (
        f"Согласована цена: {price} ₽{parts_note}.\n"
        f"Реквизиты:\n{requisites}\n"
        "Оплата — экран «Оплатить» или чек в боте."
    )
    store.log_manager_out(
        app.id,
        thread_line.strip(),
        customer_telegram_id=customer_id,
        manager_telegram_id=message.from_user.id,  # type: ignore[union-attr]
        kind="quote",
    )
    store.push_customer_message(
        customer_id, thread_line.strip(), kind="quote", application_id=app.id
    )
    from bot.customer_notify import notify_customer_manager_reply

    await notify_customer_manager_reply(
        message.bot,
        app,
        kind="quote",
        hint=(f"Платёж 1 из 3: {app.amount_due()} ₽ · всего {price} ₽" if app.payment_stages else text.split("\n", 1)[-1].strip()[:120]),
        manager_id=message.from_user.id,  # type: ignore[union-attr]
    )
    await send_to_forum(
        message.bot,
        app,
        f"💰 <b>Цена {price} ₽</b> · статус: {status_label(app.status)}",
    )
    return_to_chat = data.get("return_to_chat")
    await state.clear()
    await message.answer(
        f"✓ <b>{price} ₽</b> · <code>{app.id[:8]}</code> · {status_label(app.status)}"
    )
    if return_to_chat:
        await _enter_chat_room(message, state, app, manager_id=message.from_user.id)  # type: ignore[union-attr]
    else:
        await message.answer(
            application_screen(app.id),
            reply_markup=manager_app_kb(
                app.id,
                in_chat=False,
                manager_id=message.from_user.id,  # type: ignore[union-attr]
            ),
        )


@router.message(
    ManagerChatRoom.active,
    F.text.in_({"🏁 Выйти из диалога", "🏁 Закрыть чат"}),
)
async def chat_exit(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Диалог завершён.", reply_markup=main_menu_kb("manager"))


@router.message(ManagerChatRoom.active, F.text.in_(_ROOM_BLOCKED))
async def chat_menu_guard(message: Message) -> None:
    await message.answer(
        "Вы в диалоге с клиентом. Нажмите "
        "«🏁 Выйти из диалога» на нижней клавиатуре."
    )


@router.message(ManagerChatRoom.active)
async def chat_room_message(message: Message, state: FSMContext) -> None:
    if not _is_manager(message.from_user.id):  # type: ignore[union-attr]
        return
    text = (message.text or "").strip()
    if not text or text.startswith("/"):
        return
    data = await state.get_data()
    ok_act, tip = store.manager_may_act_on_application(
        data["app_id"], message.from_user.id  # type: ignore[union-attr]
    )
    if not ok_act:
        await message.answer(tip)
        return
    ok, _pushed = await deliver_to_customer(
        message.bot,
        application_id=data["app_id"],
        customer_id=int(data["customer_id"]),
        manager_id=message.from_user.id,  # type: ignore[union-attr]
        text=text,
    )
    stamp = short_time(utc_now_iso())
    await message.answer(f"{'✓' if ok else '·'} клиенту · {stamp}")
