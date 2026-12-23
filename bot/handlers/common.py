from html import escape

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.config import settings
from bot.keyboards import role_choice_kb
from bot.menu_kb import main_menu_for_user, update_panel_menu
from bot.draft_flow_track import purge_draft_flow_messages
from bot.reply_menu import (
    consume_user_nav,
    recover_customer_menu_keyboard,
    remember_menu_anchor,
    restore_customer_main_menu,
)
from bot.role_access import current_role, role_allowed, select_role, split_mode
from bot.storage import store
from bot.handlers.acquisition_survey import router as survey_router

router = Router(name="common")
router.include_router(survey_router)

ROLE_NAMES = {
    "customer": "заказчик",
    "executor": "исполнитель",
    "manager": "менеджер",
    "administrator": "администратор",
    "superuser": "суперпользователь",
}


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    payload = (message.text or "").split(maxsplit=1)
    if len(payload) == 2 and payload[1].startswith("staff_"):
        token = payload[1][6:]
        if not token or len(token) > 48:
            await message.answer("Приглашение недействительно")
            return
        await message.answer(
            "Вас пригласили на рабочую роль. Подтвердите, что хотите использовать этот Telegram-аккаунт.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="Принять", callback_data=f"staff:claim:{token}")],
                [InlineKeyboardButton(text="Отказаться", callback_data="staff:decline")],
            ]),
        )
        return
    try:
        from bot.owner_events import resolve_start

        start_payload = payload[1] if len(payload) == 2 else ""
        resolve_start(
            store, telegram_id=message.from_user.id, payload=start_payload,
            update_id=message.message_id,
        )
    except Exception:
        pass
    await state.clear()
    from bot.executor_notify import active_executor_sessions
    active_executor_sessions.discard(message.from_user.id)
    from bot.staff_access import is_owner
    from bot.role_access import initial_role

    uid = message.from_user.id
    if is_owner(uid):
        await message.answer("Выберите роль для работы.", reply_markup=role_choice_kb())
        return
    role = await current_role(message.from_user.id)  # type: ignore[arg-type]
    first_start = not role
    if not role or (not split_mode() and not role_allowed(uid, role)):
        role = initial_role(uid)
        error = await select_role(uid, role)
        if error:
            await message.answer(error)
            return
    if role:
        await update_panel_menu(message.bot, uid, role)
        extra = ""
        if role == "customer":
            uid = message.from_user.id  # type: ignore[union-attr]
            n = store.customer_unread_total(uid)
            if n:
                extra = f"\n🔴 Непрочитанных от менеджера: <b>{n}</b> — «Мои заявки»."
        uid = message.from_user.id  # type: ignore[union-attr]
        greeting = (
            f"Снова здравствуйте. Роль: {ROLE_NAMES.get(role, role)}.{extra}\n"
            "<i>Заказчик и исполнитель не общаются напрямую — только с менеджером.</i>"
        )
        if first_start:
            welcome = (store.admin_settings.get("bot_welcome") or "Добро пожаловать в биржу интеллектуального труда.").strip()
            if role == "customer":
                greeting = escape(welcome) + "\n\nЗаполните заявку — менеджер свяжется с вами."
            else:
                await message.answer(escape(welcome))
        sent = await message.answer(
            greeting,
            reply_markup=main_menu_for_user(uid),
        )
        if role == "customer":
            from bot.handlers.acquisition_survey import show_survey
            await show_survey(message, first_start=first_start)
        if role == "customer":
            remember_menu_anchor(uid, sent.message_id)
            from bot.customer_feed import refresh_customer_feed
            await refresh_customer_feed(message.bot, store, uid)
        elif role == "executor" and message.bot:
            from bot.executor_offers import sync_executor_offers
            from bot.executor_notify import notify_executor_messages
            await sync_executor_offers(message.bot, uid)
            await notify_executor_messages(message.bot, uid)
        return


@router.callback_query(F.data == "staff:decline")
async def decline_staff_invitation(callback: CallbackQuery) -> None:
    await callback.message.edit_text("Приглашение отклонено.")  # type: ignore[union-attr]
    await callback.answer()


@router.callback_query(F.data.startswith("staff:claim:"))
async def claim_staff_invitation(callback: CallbackQuery) -> None:
    from bot.staff_access import StaffAccessError, claim_invitation
    from bot.staff_registry import staff_ids_for_role

    token = (callback.data or "").split(":", 2)[2]
    try:
        invitation = claim_invitation(token=token, claimant_id=callback.from_user.id)
    except StaffAccessError as exc:
        await callback.answer(exc.message, show_alert=True)
        return
    if invitation["state"] == "approved":
        await callback.message.edit_text("Рабочая роль назначена. Нажмите /start, чтобы открыть меню.")
        await callback.answer()
        return
    await callback.message.edit_text(  # type: ignore[union-attr]
        "Запрос передан владельцу. Доступ появится после подтверждения."
    )
    await callback.answer()
    if callback.bot:
        for owner_id in staff_ids_for_role("superuser"):
            try:
                await callback.bot.send_message(
                    owner_id,
                    f"Приглашение принято: {escape(invitation['name'])}. "
                    f"Telegram ID {callback.from_user.id}. Откройте админ-панель для подтверждения.",
                )
            except Exception:
                pass


@router.callback_query(F.data.startswith("role:"))
async def pick_role(callback: CallbackQuery, state: FSMContext) -> None:
    role = (callback.data or "").split(":", 1)[1]
    uid = callback.from_user.id
    error = await select_role(uid, role)
    if error:
        label = ROLE_NAMES.get(role, "неизвестный")
        if error.startswith("Переключение"):
            await callback.answer(error, show_alert=True)
        else:
            await callback.answer(
                f"Режим «{label}» недоступен для вашего аккаунта. "
                "Если вам выдали приглашение, откройте его в этом боте.",
                show_alert=True,
            )
        return
    await state.clear()
    from bot.executor_notify import active_executor_sessions
    active_executor_sessions.discard(uid)
    if role != "customer":
        store.clear_customer_active_dialog(uid)
    store.clear_customer_apps_list_mid(uid)
    store.clear_customer_pick_app_mid(uid)
    await callback.answer()
    await update_panel_menu(callback.bot, uid, role)
    try:
        await callback.message.edit_text(f"Роль: {ROLE_NAMES.get(role, role)}.")  # type: ignore[union-attr]
    except TelegramBadRequest as error:
        # A network timeout can happen after Telegram has applied the edit.
        # Replaying this durable event must still finish the CRM transaction.
        if "message is not modified" not in error.message.lower():
            raise
    extra = ""
    if role == "customer":
        n = store.customer_unread_total(callback.from_user.id)
        if n:
            extra = f"\n\n🔴 Непрочитанных от менеджера: <b>{n}</b> — откройте «Мои заявки»."
    if role == "administrator" and (settings.webapp_public_url or "").strip():
        extra = "\n\nКнопка <b>Админ-панель</b> рядом со строкой сообщения открывает рабочую панель."
    elif role == "superuser" and (settings.webapp_public_url or "").strip():
        extra = "\n\nКнопка <b>Кабинет владельца</b> рядом со строкой сообщения открывает кабинет."
    elif role == "manager" and (settings.webapp_public_url or "").strip():
        extra = (
            "\n\nРабочая панель: кнопка <b>Панель</b> рядом со строкой сообщения. "
            "Список заявок, переписка с клиентом, цена."
        )
    if role == "executor" and (settings.webapp_public_url or "").strip():
        extra = "\n\nКнопка <b>Мои выплаты</b> рядом со строкой сообщения открывает начисления, переводы и чеки."
    msg = callback.message
    sent = await msg.answer(  # type: ignore[union-attr]
        "Главное меню." + extra,
        reply_markup=main_menu_for_user(callback.from_user.id),
    )
    if role == "customer":
        remember_menu_anchor(callback.from_user.id, sent.message_id)
        from bot.customer_feed import refresh_customer_feed
        await refresh_customer_feed(callback.bot, store, callback.from_user.id)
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
    from bot.customer_feed import refresh_customer_feed
    await refresh_customer_feed(message.bot, store, uid)
    if message.bot:
        await recover_customer_menu_keyboard(
            message.bot, message.chat.id, uid
        )


@router.message(F.text == "Сменить роль")
async def change_role(message: Message, state: FSMContext) -> None:
    from bot.staff_access import is_owner

    if not is_owner(message.from_user.id):
        await message.answer("Смена роли доступна только суперпользователю.", reply_markup=main_menu_for_user(message.from_user.id))
        return
    from bot.executor_notify import active_executor_sessions
    active_executor_sessions.discard(message.from_user.id)
    data = await state.get_data()
    st = await state.get_state()
    if message.bot and (
        data.get("draft_cleanup_ids")
        or (st and str(st).startswith("NewApplication"))
    ):
        await purge_draft_flow_messages(message.bot, message.chat.id, state)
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
        "Менеджер: «Новые заявки» / «Заявки в работе» или Mini App «📱 Панель».\n"
        "/cancel — отмена ввода.\n"
        "Менеджер в чате: /exit — выйти из переписки по заявке.\n"
        "Заказчик в диалоге по заявке: /exit или «🏁 Выйти из диалога»."
    )
