from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.config import settings
from bot.keyboards import role_choice_kb
from bot.menu_kb import main_menu_for_user
from bot.draft_flow_track import purge_draft_flow_messages
from bot.reply_menu import (
    consume_user_nav,
    recover_customer_menu_keyboard,
    remember_menu_anchor,
    restore_customer_main_menu,
)
from bot.storage import store

router = Router(name="common")

ROLE_NAMES = {
    "customer": "заказчик",
    "executor": "исполнитель",
    "manager": "менеджер",
}


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    from bot.executor_notify import active_executor_sessions
    active_executor_sessions.discard(message.from_user.id)
    role = store.get_role(message.from_user.id)  # type: ignore[union-attr]
    if role:
        extra = ""
        if role == "customer":
            uid = message.from_user.id  # type: ignore[union-attr]
            n = store.customer_unread_total(uid)
            if n:
                extra = f"\n🔴 Непрочитанных от менеджера: <b>{n}</b> — «Мои заявки»."
        uid = message.from_user.id  # type: ignore[union-attr]
        sent = await message.answer(
            f"Снова здравствуйте. Роль: {ROLE_NAMES.get(role, role)}.{extra}\n"
            "<i>Заказчик и исполнитель не общаются напрямую — только с менеджером.</i>",
            reply_markup=main_menu_for_user(uid),  # type: ignore[arg-type]
        )
        if role == "customer":
            remember_menu_anchor(uid, sent.message_id)
        elif role == "executor" and message.bot:
            from bot.executor_offers import sync_executor_offers
            from bot.executor_notify import notify_executor_messages
            await sync_executor_offers(message.bot, uid)
            await notify_executor_messages(message.bot, uid)
        return
    from bot.formatting import escape_html
    welcome = (store.admin_settings.get("bot_welcome") or "Биржа интеллектуального труда (тестовый бот).").strip()
    await message.answer(
        escape_html(welcome) + "\nВыберите роль:",
        reply_markup=role_choice_kb(),
    )


@router.callback_query(F.data.startswith("role:"))
async def pick_role(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    from bot.executor_notify import active_executor_sessions
    active_executor_sessions.discard(callback.from_user.id)
    role = callback.data.split(":", 1)[1]
    uid = callback.from_user.id
    store.set_role(uid, role)
    if role != "customer":
        store.clear_customer_active_dialog(uid)
    store.clear_customer_apps_list_mid(uid)
    store.clear_customer_pick_app_mid(uid)
    await callback.message.edit_text(f"Роль: {ROLE_NAMES.get(role, role)}.")  # type: ignore[union-attr]
    extra = ""
    if role == "customer":
        n = store.customer_unread_total(callback.from_user.id)
        if n:
            extra = f"\n\n🔴 Непрочитанных от менеджера: <b>{n}</b> — откройте «Мои заявки»."
    if role == "manager" and (settings.webapp_public_url or "").strip():
        extra = (
            "\n\nРабочая панель: кнопка <b>📱 Панель</b> (Mini App). "
            "Список заявок, переписка с клиентом, цена."
        )
    elif role == "manager" and settings.forum_chat_id():
        extra = (
            "\n\nЧат с клиентами: <b>супергруппа с темами</b> "
            "(одна заявка = одна тема). Лучше включить Mini App: WEBAPP_PUBLIC_URL в .env."
        )
    msg = callback.message
    sent = await msg.answer(  # type: ignore[union-attr]
        "Главное меню. Прототип — данные в `data/store.json`." + extra,
        reply_markup=main_menu_for_user(callback.from_user.id),
    )
    if role == "customer":
        remember_menu_anchor(callback.from_user.id, sent.message_id)
    await callback.answer()
    if role == "executor" and callback.bot:
        from bot.executor_offers import sync_executor_offers
        from bot.executor_notify import notify_executor_messages
        await sync_executor_offers(callback.bot, uid)
        await notify_executor_messages(callback.bot, uid)
    if role in ("manager", "executor") and callback.bot:
        from bot.executor_payout import notify_payout_started, notify_requisites_confirmed, notify_requisites_change, send_receipt
        for payout in list(store.executor_payouts):
            order = store.orders.get(payout.get("order_id"))
            if not order or uid not in (order.manager_telegram_id, order.executor_telegram_id):
                continue
            if order.status == "payout_pending":
                await notify_payout_started(callback.bot, order)
                await notify_requisites_change(callback.bot, order, payout)
                await notify_requisites_confirmed(callback.bot, order, payout)
            if payout.get("receipt_pending"):
                await send_receipt(callback.bot, order, payout)


@router.message(Command("menu"))
async def cmd_menu(message: Message, state: FSMContext) -> None:
    """Вернуть нижние кнопки, если пропали после удаления служебного сообщения."""
    uid = message.from_user.id  # type: ignore[union-attr]
    role = store.get_role(uid)
    if role != "customer":
        await message.answer(
            "Команда для заказчика. «Сменить роль» или /start.",
            reply_markup=main_menu_for_user(uid),
        )
        return
    await consume_user_nav(message)
    if message.bot:
        await recover_customer_menu_keyboard(
            message.bot, message.chat.id, uid
        )


@router.message(F.text == "Сменить роль")
async def change_role(message: Message, state: FSMContext) -> None:
    from bot.executor_notify import active_executor_sessions
    active_executor_sessions.discard(message.from_user.id)
    data = await state.get_data()
    st = await state.get_state()
    app_id = data.get("app_id")
    if message.bot and (
        data.get("draft_cleanup_ids")
        or (st and str(st).startswith("NewApplication"))
    ):
        await purge_draft_flow_messages(message.bot, message.chat.id, state)
    if app_id and app_id in store.applications:
        app = store.applications[app_id]
        if app.status == "draft":
            del store.applications[app_id]
            store.save()
    await state.clear()
    await consume_user_nav(message)
    await message.answer("Выберите роль:", reply_markup=role_choice_kb())


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext) -> None:
    from bot.executor_notify import active_executor_sessions
    active_executor_sessions.discard(message.from_user.id)
    data = await state.get_data()
    app_id = data.get("app_id")
    st = await state.get_state()
    if message.bot and (
        data.get("draft_cleanup_ids")
        or (st and str(st).startswith("NewApplication"))
    ):
        await purge_draft_flow_messages(message.bot, message.chat.id, state)
    if app_id and app_id in store.applications:
        app = store.applications[app_id]
        if app.status == "draft":
            del store.applications[app_id]
            store.save()
    await state.clear()
    await consume_user_nav(message)
    role = store.get_role(message.from_user.id) or "customer"
    if role == "customer" and message.bot:
        await restore_customer_main_menu(
            message.bot,
            message.chat.id,
            message.from_user.id,  # type: ignore[arg-type]
            anchor=message,
        )
    else:
        await message.answer(
            "Действие отменено.",
            reply_markup=main_menu_for_user(message.from_user.id),  # type: ignore[arg-type]
        )


@router.message(Command("exit"))
async def cmd_exit_chat(message: Message, state: FSMContext) -> None:
    from bot.executor_notify import active_executor_sessions
    active_executor_sessions.discard(message.from_user.id)
    store.clear_customer_active_dialog(message.from_user.id)  # type: ignore[arg-type]
    await state.clear()
    role = store.get_role(message.from_user.id) or "customer"
    await message.answer(
        "Выход.",
        reply_markup=main_menu_for_user(message.from_user.id),  # type: ignore[arg-type]
    )


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(
        "Команды:\n"
        "/start — меню\n"
        "/help — эта справка\n\n"
        "Документация MVP: `project/Техническая документация/`.\n"
        "Менеджер: «Новые заявки» / «Заявки в работе» или тема в супергруппе.\n"
        "/cancel — отмена ввода.\n"
        "Менеджер в чате: /exit — выйти из переписки по заявке.\n"
        "Заказчик в диалоге по заявке: /exit или «🏁 Выйти из диалога»."
    )
