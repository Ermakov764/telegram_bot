import logging
from datetime import date, datetime, timedelta

from bot import draft_wizard as wizard

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CopyTextButton, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.config import settings
from bot.customer_edit import customer_edit_menu_kb, customer_edit_menu_text
from bot.customer_notify import dismiss_customer_notify
from bot.manager_delivery import flush_manager_events, queue_manager_event
from bot.application_attachments import (
    commit_and_forward_draft_files,
)
from bot.draft_attachments_step import (
    process_attachment_batch,
    schedule_draft_attachment_album,
    send_attachments_prompt,
)
from bot.draft_flow_track import draft_track_msg, purge_draft_flow_messages
from bot.customer_chat_panel import open_customer_chat_panel
from bot.chat_session_track import chat_track_msg, purge_chat_session_messages
from bot.customer_nav_restore import (
    dismiss_customer_nav_on_chat_exit,
    drop_customer_chat_hint,
)
from bot.customer_screen_kind import (
    message_is_customer_application_card,
    message_is_customer_edit_menu,
    message_is_customer_notify,
    message_is_customer_pick_app,
    message_replaceable_nav_screen,
)
from bot.customer_apps_list import (
    message_is_customer_apps_list,
    navigate_customer_apps_list,
    purge_pick_app_plaque,
    send_customer_apps_list,
    parse_list_callback,
    purge_other_list_plaques,
    show_customer_apps_list,
)
from bot.customer_dialogue import (
    customer_application_screen,
    customer_app_kb,
    message_is_customer_chat_panel,
)
from bot.customer_history_view import (
    handle_history_callback,
    send_or_edit_history,
    message_is_customer_history,
)
from bot.customer_limits import (
    album_cap_message,
    attachment_too_large,
    check_customer_send_quota,
)
from bot.customer_messaging import (
    batch_ack,
    customer_disallowed_media_reason,
    deliver_customer_message,
    telegram_message_payload,
)
from bot.media_group_buffer import schedule_media_group
from bot.formatting import escape_html
from bot.menu_kb import main_menu_for_user
from bot.reply_menu import (
    consume_user_nav,
    delete_message_ids,
    after_chat_menu_text,
    clear_finish_dialog_plaque,
    refresh_customer_main_menu_keyboard,
    restore_customer_main_menu,
)
from bot.keyboards import (
    parts_count_kb,
    submit_success_kb,
    work_types_kb,
)
from bot.states import (
    CustomerChatRoom,
    EditApplication,
    NewApplication,
    PaymentReceipt,
    WriteManager,
)
from bot.storage import store, utc_now_iso
from bot import draft_access
from bot.role_access import split_mode
from bot.work_types import WORK_TYPES

router = Router(name="customer")
log = logging.getLogger("customer")

WT_BY_CODE = {code: (code, name, parts) for code, name, parts in WORK_TYPES}


_PICK_APP_PROMPT = "По какой заявке вопрос? (обязательно выберите кнопку)"
_PICK_APP_AGAIN = (
    "Сначала выберите заявку — иначе менеджер не поймёт, о чём вопрос:"
)


async def _show_pick_app_plaque(
    bot, chat_id: int, uid: int, apps: list, *, text: str | None = None
) -> None:
    """Одна плашка выбора заявки — повторное «Написать менеджеру» правит её."""
    from aiogram.exceptions import TelegramBadRequest

    body = text or _PICK_APP_PROMPT
    kb = _pick_application_kb(apps)
    mid = store.get_customer_pick_app_mid(uid)
    if mid:
        try:
            await bot.edit_message_text(
                body, chat_id=chat_id, message_id=mid, reply_markup=kb
            )
            return
        except TelegramBadRequest as exc:
            low = (exc.message or "").lower()
            if "not modified" in low:
                return
            if "not found" not in low:
                try:
                    await bot.edit_message_reply_markup(
                        chat_id=chat_id, message_id=mid, reply_markup=kb
                    )
                    return
                except TelegramBadRequest as exc2:
                    low2 = (exc2.message or "").lower()
                    if "not modified" in low2:
                        return
    await purge_pick_app_plaque(bot, chat_id, uid)
    sent = await bot.send_message(chat_id, body, reply_markup=kb)
    store.set_customer_pick_app_mid(uid, sent.message_id)


def _pick_application_kb(apps: list) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"{a.work_type_name}: {a.topic[:40]}",
                    callback_data=f"cust:chat:{a.id[:8]}",
                )
            ]
            for a in sorted(apps, key=lambda x: x.created_at, reverse=True)[:10]
        ]
    )


_CUSTOMER_CHAT_BLOCKED = frozenset(
    {"Почта", "Оплата", "Новая заявка", "Мои заявки", "Мои заказы", "Мои заказы · проверить", "Написать менеджеру", "Сменить роль"}
)

_OTHER_ROLE_MENU = frozenset(
    {
        "Новые заявки",
        "Заявки в работе",
        "Все активные",
        "Очередь задач",
        "Активные заявки",
        "Заявки на котировку",
        "Предложения",
        "Мои заказы",
    }
)


def _editable_app(prefix: str, user_id: int):
    app = store.find_by_id_prefix(prefix)
    if not app:
        return None
    return store.customer_can_edit_application(app.id, user_id)


async def _notify_managers_new_application(bot, app) -> None:
    queue_manager_event(
        app,
        key=f"new:{app.id}",
        text=(
            f"<b>Новая заявка</b> <code>{app.id[:8]}</code>\n"
            f"{escape_html(app.work_type_name)} — {escape_html(app.topic[:80])}\n"
            f"Заказчик tg:<code>{app.customer_telegram_id}</code>\n"
            f"Вложений: {len(app.draft_attachments)}"
        ),
    )
    await flush_manager_events(bot, application_id=app.id)


async def _notify_managers_application_edited(bot, app, note: str) -> None:
    store.touch_application_after_customer_edit(app.id, note=note)
    queue_manager_event(
        app,
        key=f"edited:{app.id}:{utc_now_iso()}",
        text=(
            f"✏️ Клиент изменил заявку <code>{app.id[:8]}</code>\n"
            f"{escape_html(note)}\n"
            f"{escape_html(app.work_type_name)} — {escape_html(app.topic[:60])}"
        ),
    )
    await flush_manager_events(bot, application_id=app.id)


async def _enter_customer_chat(
    target: Message, state: FSMContext, app, *, uid: int
) -> None:
    if target.bot:
        await dismiss_customer_notify(target.bot, target.chat.id, app.id)
    previous_app_id = store.get_customer_active_dialog(uid)
    store.set_customer_active_dialog(uid, app.id)
    await state.set_state(CustomerChatRoom.active)
    panel_mid = await open_customer_chat_panel(
        target,
        uid=uid,
        application_id=app.id,
        app=app,
    )
    if previous_app_id and previous_app_id != app.id:
        previous_ids = [
            store.pop_customer_chat_panel(uid, previous_app_id),
            store.pop_customer_chat_hint(uid, previous_app_id),
        ]
        await delete_message_ids(target.bot, target.chat.id, [mid for mid in previous_ids if mid])
    await state.update_data(
        application_id=app.id,
        customer_id=uid,
        nav_panel_mid=panel_mid,
        nav_hint_mid=store.get_customer_chat_hint(uid, app.id),
        chat_session_cleanup_ids=[],
    )


async def _reply_apps_list(
    message: Message,
    uid: int,
    *,
    mode: str = "active",
    page: int = 0,
    from_menu: bool = False,
) -> None:
    bot = message.bot
    chat_id = message.chat.id
    if not bot:
        return
    if from_menu:
        await send_customer_apps_list(bot, chat_id, uid, mode, page)
        return
    mid = store.get_customer_apps_list_mid(uid)
    if mid:
        await navigate_customer_apps_list(
            bot,
            chat_id,
            uid,
            mode,
            page,
            clicked_message_id=mid,
        )
        return
    await purge_other_list_plaques(bot, chat_id, uid, keep=None)
    await show_customer_apps_list(message, uid, mode, page)


def _require_customer(message: Message) -> bool:
    return store.get_role(message.from_user.id) == "customer"  # type: ignore[union-attr]


def _customer_chat_session(uid: int) -> bool:
    """Заказчик или уже открыт диалог (тест: один tg на роли)."""
    role = store.get_role(uid)
    if role == "manager":
        return False
    if role == "customer":
        return True
    if store.get_customer_active_dialog(uid):
        return True
    return False


def _require_customer_user(user_id: int) -> bool:
    return store.get_role(user_id) == "customer"


def _track_product(
    uid: int,
    event_name: str,
    *,
    attempt_id: str | None = None,
    screen_id: str | None = None,
    action_id: str | None = None,
    properties: dict | None = None,
) -> None:
    """Best-effort UX telemetry; never affects the customer flow."""
    try:
        from bot.owner_events import track_product_event

        track_product_event(
            store, telegram_id=uid, event_name=event_name,
            attempt_id=attempt_id, session_id=attempt_id, screen_id=screen_id,
            action_id=action_id, properties=properties,
        )
    except Exception:
        log.debug("Customer telemetry failed", exc_info=True)


async def _deny_unless_customer(callback: CallbackQuery) -> bool:
    if not _require_customer_user(callback.from_user.id):
        await callback.answer(
            "Кнопки заказчика. Сначала «Сменить роль» → Заказчик.",
            show_alert=True,
        )
        return False
    return True


async def _abort_new_application_draft(
    callback: CallbackQuery, state: FSMContext, *, toast: str
) -> None:
    data = await state.get_data()
    app_id = data.get("app_id")
    if app_id:
        app = await draft_access.read_draft(callback.from_user.id, app_id)
        if app and app.status == "draft":
            _track_product(
                callback.from_user.id, "application_cancelled",
                attempt_id=app.id, screen_id="new_application",
                properties={"reason_code": "user_cancel"},
            )
            await draft_access.delete_draft(callback.from_user.id, app_id)
    msg = callback.message
    if msg and msg.bot:
        if isinstance(msg, Message) and msg.message_id:
            await draft_track_msg(state, msg)
        await purge_draft_flow_messages(msg.bot, msg.chat.id, state)
    await state.clear()
    if callback.message and callback.message.bot:
        await restore_customer_main_menu(
            callback.message.bot,
            callback.message.chat.id,
            callback.from_user.id,
            anchor=None,
        )
    await callback.answer(toast)


async def _discard_new_application_draft_on_menu(
    message: Message, state: FSMContext
) -> bool:
    """Сброс черновика «Новая заявка» при переходе в другое меню (без отмены кнопкой)."""
    st = await state.get_state()
    data = await state.get_data()
    in_new = bool(st and str(st).startswith("NewApplication"))
    has_tracked = bool(data.get("draft_cleanup_ids"))
    app_id = data.get("app_id")
    has_draft_app = False
    if app_id:
        has_draft_app = (await draft_access.read_draft(message.from_user.id, app_id)) is not None  # type: ignore[union-attr]
    if not in_new and not has_tracked and not has_draft_app:
        return False
    if has_draft_app:
        _track_product(
            message.from_user.id, "application_cancelled",  # type: ignore[union-attr]
            attempt_id=app_id, screen_id="new_application",
            properties={"reason_code": "navigate_away"},
        )
        await draft_access.delete_draft(message.from_user.id, app_id)  # type: ignore[union-attr]
    if message.bot:
        await purge_draft_flow_messages(message.bot, message.chat.id, state)
    await state.clear()
    return True


async def _abort_new_application_draft_message(
    message: Message, state: FSMContext
) -> None:
    data = await state.get_data()
    app_id = data.get("app_id")
    uid = message.from_user.id  # type: ignore[union-attr]
    if app_id:
        app = await draft_access.read_draft(uid, app_id)
        if app and app.status == "draft":
            _track_product(
                uid, "application_cancelled",
                attempt_id=app.id, screen_id="new_application",
                properties={"reason_code": "user_cancel"},
            )
            await draft_access.delete_draft(uid, app_id)
    if message.bot:
        await purge_draft_flow_messages(message.bot, message.chat.id, state)
    await state.clear()
    if message.bot:
        await restore_customer_main_menu(
            message.bot, message.chat.id, uid, anchor=None
        )
    await consume_user_nav(message)


@router.message(F.text == "Новая заявка")
async def new_application(message: Message, state: FSMContext) -> None:
    if not _require_customer(message):
        await message.answer("Доступно только заказчику. Нажмите «Сменить роль».")
        return
    uid = message.from_user.id  # type: ignore[union-attr]
    unpaid = sum(1 for app in store.applications.values() if app.customer_telegram_id == uid and app.status in ("awaiting_price", "awaiting_payment", "payment_verification"))
    if unpaid >= 5:
        return await message.answer("У вас уже 5 неоплаченных заявок. Дождитесь оплаты или завершения одной из них.")
    if message.bot:
        await purge_other_list_plaques(
            message.bot, message.chat.id, uid, keep=None
        )
    await _discard_new_application_draft_on_menu(message, state)
    if message.bot:
        await clear_finish_dialog_plaque(
            message.bot, message.chat.id, uid, anchor=message
        )
    await consume_user_nav(message)
    app = await draft_access.create_draft(message.from_user.id)  # type: ignore[union-attr]
    _track_product(
        uid, "application_started",
        attempt_id=app.id, screen_id="new_application",
        properties={"surface": "telegram_bot"},
    )
    _track_product(uid, "screen_opened", attempt_id=app.id, screen_id="new_application")
    _track_draft_step(app, "work_type", viewed=True)
    await state.set_state(NewApplication.work_type)
    await state.update_data(app_id=app.id, app_user_id=uid, draft_cleanup_ids=[])
    store.clear_customer_active_dialog(uid)
    await wizard.hide_main_menu(message, state, uid)
    await wizard.show_step(message, state, app, 'work_type')


async def _draft_app(state: FSMContext):
    data = await state.get_data()
    return await draft_access.read_draft(data.get('app_user_id'), data.get('app_id', ''))


def _track_draft_step(app, step, *, viewed: bool = False) -> None:
    if not app or not step:
        return
    _track_product(
        app.customer_telegram_id,
        "form_step_viewed" if viewed else "form_step_completed",
        attempt_id=app.id, screen_id=step,
        properties={"step_id": step, "field_id": step},
    )
    if viewed:
        _track_product(
            app.customer_telegram_id, "screen_opened",
            attempt_id=app.id, screen_id=step,
        )


async def _draft_step(message, state, app, step):
    if step == "attachments":
        await _begin_attachments_step(message, state)
    else:
        if step == "deadline_time" and not (await state.get_data()).get("draft_date"):
            if app.customer_deadline_at:
                value = datetime.fromisoformat(app.customer_deadline_at).astimezone(
                    wizard.MOSCOW
                )
                await state.update_data(draft_date=value.date().isoformat())
            else:
                step = "customer_deadline"
        _track_draft_step(app, step, viewed=True)
        await wizard.show_step(message, state, app, step)


async def _draft_advance(message, state, app, completed_step):
    data = await state.get_data()
    sequence = wizard.steps(app)
    if wizard.completed(app, completed_step):
        _track_draft_step(app, completed_step)
    if data.get("draft_editing"):
        missing = next(
            (step for step in sequence[:-1] if not wizard.completed(app, step)), None
        )
        if missing:
            return await _draft_step(message, state, app, missing)
        return await _show_confirm(message, state)
    index = sequence.index(completed_step)
    await _draft_step(message, state, app, sequence[index + 1])


@router.callback_query(NewApplication.work_type, F.data.startswith("wt:"))
async def on_work_type(callback: CallbackQuery, state: FSMContext) -> None:
    code = callback.data.split(":", 1)[1]
    if code == "cancel":
        return await _abort_new_application_draft(
            callback, state, toast="Заявка отменена"
        )
    app = await _draft_app(state)
    wt = WT_BY_CODE.get(code)
    if not app or app.customer_telegram_id != callback.from_user.id or not wt:
        return await callback.answer("Выбор недоступен", show_alert=True)
    if app.work_type_code != code:
        app.parts_count = 0
        app.work_details = {}
    app.work_type_code, app.work_type_name = wt[:2]
    await draft_access.save_draft(app)
    await state.update_data(requires_parts=wt[2])
    _track_product(
        callback.from_user.id,
        "category_selected",
        attempt_id=app.id,
        screen_id="work_type",
        properties={"category_id": code, "step_id": "work_type"},
    )
    await callback.answer()
    await _draft_advance(callback.message, state, app, "work_type")


@router.callback_query(
    StateFilter(None),
    F.data.startswith(("draft:", "wt:", "parts:", "app:att:"))
    | F.data.in_({"app:submit", "app:cancel"}),
)
async def recover_draft_callback(callback: CallbackQuery, state: FSMContext) -> None:
    """Restore the persisted draft when an old keyboard survives a restart."""
    if not await _deny_unless_customer(callback):
        return
    drafts = await draft_access.list_drafts(callback.from_user.id)
    if not drafts:
        await callback.answer(
            "Эта форма уже закрыта. Откройте «Новая заявка» в меню.",
            show_alert=True,
        )
        return
    latest = max(drafts, key=lambda item: item.get("created_at") or "")
    app = await draft_access.read_draft(callback.from_user.id, latest["id"])
    if not app:
        await callback.answer("Черновик недоступен", show_alert=True)
        return
    _track_product(
        app.customer_telegram_id, "application_resumed",
        attempt_id=app.id, screen_id="new_application",
        properties={"step_id": "work_type"},
    )
    await state.update_data(
        app_id=app.id,
        app_user_id=callback.from_user.id,
        draft_cleanup_ids=[],
        draft_screen_mid=callback.message.message_id,
    )
    if callback.data in {"app:cancel", "wt:cancel"}:
        await _abort_new_application_draft(callback, state, toast="Заявка отменена")
        return
    await callback.answer("Черновик восстановлен. Продолжите заполнение.")
    await _next_type_details(callback.message, state, app)


@router.callback_query(F.data == "app:cancel")
async def cancel_app_draft(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _deny_unless_customer(callback):
        return
    current = await state.get_state()
    if current and current.startswith("NewApplication"):
        return await _abort_new_application_draft(
            callback, state, toast="Заявка отменена"
        )
    await callback.answer()


@router.message(
    StateFilter(NewApplication), F.text.in_({"Отмена", "Отменить", "Отменить заявку"})
)
async def cancel_app_draft_text(message: Message, state: FSMContext) -> None:
    if _require_customer(message):
        await _abort_new_application_draft_message(message, state)


async def _draft_set_date(message, state, app, value):
    if value < wizard.local_now().date():
        return await wizard.show_step(
            message,
            state,
            app,
            "customer_deadline",
            error="Эта дата уже прошла. Выберите другую дату.",
        )
    await state.update_data(draft_date=value.isoformat())
    await wizard.show_step(message, state, app, "deadline_time")


async def _draft_set_time(message, state, app, text):
    data = await state.get_data()
    try:
        value = wizard.deadline_value(data.get("draft_date", ""), text)
    except ValueError as exc:
        return await wizard.show_step(
            message, state, app, "deadline_time", error=str(exc)
        )
    await state.update_data(draft_deadline=value)
    await state.set_state(NewApplication.deadline_confirm)
    local = datetime.fromisoformat(value).astimezone(wizard.MOSCOW)
    await wizard.render(
        message,
        state,
        f"<b>Срок сдачи</b>\n{wizard.date_label(local.date())}, {local:%H:%M} МСК\n\nПроверьте дату и время.",
        InlineKeyboardMarkup(
            inline_keyboard=[
                [wizard.button("Продолжить", "draft:deadline_done")],
                [
                    wizard.button("Изменить дату", "draft:step:customer_deadline"),
                    wizard.button("Изменить время", "draft:step:deadline_time"),
                ],
                [wizard.button("Отменить заявку", "app:cancel")],
            ]
        ),
    )


@router.callback_query(StateFilter(NewApplication), F.data.startswith("draft:"))
async def draft_navigation(callback: CallbackQuery, state: FSMContext) -> None:
    app = await _draft_app(state)
    if not app or app.customer_telegram_id != callback.from_user.id:
        return await callback.answer("Черновик недоступен", show_alert=True)
    data = await state.get_data()
    if (
        data.get("draft_screen_mid")
        and callback.message.message_id != data["draft_screen_mid"]
    ):
        return await callback.answer("Откройте текущую карточку заявки.")
    parts = callback.data.split(":", 2)
    action = parts[1]
    value = parts[2] if len(parts) == 3 else ""
    current = (await state.get_state()).split(":")[-1]
    await callback.answer()
    target = callback.message
    if action == "noop":
        return
    if action == "step" and value in wizard.steps(app):
        if value != current:
            _track_product(
                app.customer_telegram_id, "form_step_back",
                attempt_id=app.id, screen_id=value,
                properties={"step_id": value, "reason_code": "navigation"},
            )
        return await _draft_step(target, state, app, value)
    if (
        action == "next"
        and current in wizard.steps(app)
        and current not in ("customer_deadline", "deadline_time", "attachments")
        and wizard.completed(app, current)
    ):
        return await _draft_advance(target, state, app, current)
    if action == "edit":
        return await _draft_edit_fields(target, state, app)
    if action == "review":
        missing = next(
            (
                step
                for step in wizard.steps(app)[:-1]
                if not wizard.completed(app, step)
            ),
            None,
        )
        if missing:
            return await _draft_step(target, state, app, missing)
        return await _show_confirm(target, state)
    if action in ("calendar", "days", "date") and current == "customer_deadline":
        return await _draft_date_navigation(target, state, app, action, value, current)
    if action == "time" and current == "deadline_time":
        return await _draft_set_time(target, state, app, value)
    if action == "manual_time" and current == "deadline_time":
        return await wizard.show_step(target, state, app, "deadline_time")
    if action == "deadline_done" and current == "deadline_confirm":
        return await _draft_confirm_deadline(target, state, app, data["draft_deadline"])
    if action == "skip" and current in ("description", "journal"):
        if current == "description":
            app.description = "—"
        else:
            app.work_details["journal_target"] = ""
        await draft_access.save_draft(app)
        return await _draft_advance(target, state, app, current)
    if (
        action == "complexity"
        and current == "complexity"
        and value in ("простая", "средняя", "сложная")
    ):
        app.work_details["complexity"] = value
        await draft_access.save_draft(app)
        return await _draft_advance(target, state, app, current)
    if action == "files" and current == "attachments":
        return await _draft_manage_files(target, state, app)
    if action == "remove" and current == "attachments" and value.isdigit():
        index = int(value)
        if index < len(app.draft_attachments):
            app.draft_attachments.pop(index)
            await draft_access.save_draft(app)
        return await _begin_attachments_step(target, state)


@router.message(
    StateFilter(
        NewApplication.topic,
        NewApplication.discipline,
        NewApplication.customer_deadline,
        NewApplication.deadline_time,
        NewApplication.description,
        NewApplication.complexity,
        NewApplication.positions,
        NewApplication.page_count,
        NewApplication.journal,
        NewApplication.part_titles,
    ),
    F.text != "Оплата",
)
async def draft_text_input(message: Message, state: FSMContext) -> None:
    if not _require_customer(message):
        return
    app = await _draft_app(state)
    if not app or app.customer_telegram_id != message.from_user.id:
        return
    step = (await state.get_state()).split(":")[-1]
    text = (message.text or "").strip()
    if message.text:
        await draft_track_msg(state, message)
        await consume_user_nav(message)
    try:
        if not message.text:
            raise ValueError(
                "На этом шаге отправьте текст. Материалы можно будет приложить позже."
            )
        if step == "topic":
            if not 3 <= len(text) <= 500:
                raise ValueError("Тема должна содержать от 3 до 500 символов.")
            app.topic = text
        elif step == "discipline":
            if not 2 <= len(text) <= 200:
                raise ValueError("Дисциплина должна содержать от 2 до 200 символов.")
            app.discipline = text
        elif step == "customer_deadline":
            tokens = text.split()
            selected = wizard.parse_date(tokens[0] if len(tokens) == 2 else text)
            await _draft_set_date(message, state, app, selected)
            if len(tokens) == 2 and selected >= wizard.local_now().date():
                await _draft_set_time(message, state, app, tokens[1])
            return
        elif step == "deadline_time":
            return await _draft_set_time(message, state, app, text)
        elif step == "description":
            if not text or len(text) > 2000:
                raise ValueError(
                    "Добавьте пожелания до 2000 символов или нажмите «Пропустить»."
                )
            app.description = text
        elif step == "complexity":
            text = text.lower()
            if text not in ("простая", "средняя", "сложная"):
                raise ValueError("Выберите простую, среднюю или сложную работу.")
            app.work_details["complexity"] = text
        elif step == "positions":
            app.work_details["positions"] = _parse_draft_positions(text)
        elif step == "page_count":
            if not text.isdigit() or not 1 <= int(text) <= 10000:
                raise ValueError("Количество страниц должно быть от 1 до 10000.")
            app.work_details["page_count"] = int(text)
        elif step == "journal":
            if not text or len(text) > 200:
                raise ValueError("Название журнала должно содержать до 200 символов.")
            app.work_details["journal_target"] = "" if text in ("-", "—") else text
        elif step == "part_titles":
            lines = [line.strip() for line in text.splitlines() if line.strip()]
            if len(lines) != app.parts_count or any(len(line) > 200 for line in lines):
                raise ValueError(
                    f"Нужно {app.parts_count} названий, каждое с новой строки, до 200 символов."
                )
            app.work_details["parts"] = lines
    except ValueError as exc:
        _track_product(
            app.customer_telegram_id, "form_validation_error",
            attempt_id=app.id, screen_id=step,
            properties={"step_id": step, "field_id": step, "error_code": "step_validation"},
        )
        return await wizard.show_step(message, state, app, step, error=str(exc))
    await draft_access.save_draft(app)
    await _draft_advance(message, state, app, step)


@router.callback_query(NewApplication.parts_count, F.data.startswith("parts:"))
async def on_parts(callback: CallbackQuery, state: FSMContext) -> None:
    app = await _draft_app(state)
    value = callback.data.split(":")[1]
    if (
        not app
        or app.customer_telegram_id != callback.from_user.id
        or not value.isdigit()
        or not 2 <= int(value) <= 10
    ):
        return await callback.answer("Выберите от 2 до 10 частей.", show_alert=True)
    app.parts_count = int(value)
    await draft_access.save_draft(app)
    await callback.answer()
    await _draft_advance(callback.message, state, app, "parts_count")


async def _next_type_details(message: Message, state: FSMContext, app) -> None:
    step = next(
        (step for step in wizard.steps(app) if not wizard.completed(app, step)),
        "attachments",
    )
    await _draft_step(message, state, app, step)


async def _begin_attachments_step(message: Message, state: FSMContext) -> None:
    app = await _draft_app(state)
    if not app:
        return
    _track_draft_step(app, "attachments", viewed=True)
    await state.set_state(NewApplication.attachments)
    await state.update_data(att_overflow_note="")
    await send_attachments_prompt(message, state, app.id)


async def _show_confirm(message: Message, state: FSMContext) -> None:
    app = await _draft_app(state)
    if not app:
        return
    from bot.application_details import format_application_details
    from bot.application_attachments import attachment_count_text

    details = format_application_details(app)
    if app.customer_deadline_at:
        deadline = datetime.fromisoformat(app.customer_deadline_at).astimezone(
            wizard.MOSCOW
        )
        details = details.replace(
            deadline.strftime("%d.%m.%Y %H:%M МСК"),
            f"{wizard.date_label(deadline.date())}, {deadline:%H:%M} МСК",
        )
    text = (
        "<b>Проверьте заявку</b>\n"
        f"{escape_html(app.work_type_name)} · {escape_html(app.topic)}\n"
        f"{details}"
        f"Материалы — {attachment_count_text(app)}\n"
    )
    if app.description and app.description not in ("-", "—"):
        text += f"\n<b>Пожелания</b>\n{escape_html(app.description)}\n"
    _track_product(
        app.customer_telegram_id, "screen_opened",
        attempt_id=app.id, screen_id="confirm",
    )
    await state.set_state(NewApplication.confirm)
    await state.update_data(draft_editing=False)
    await wizard.render(
        message,
        state,
        text,
        InlineKeyboardMarkup(
            inline_keyboard=[
                [wizard.button("Отправить заявку", "app:submit")],
                [wizard.button("Изменить данные", "draft:edit")],
                [wizard.button("Изменить материалы", "app:att:back")],
                [wizard.button("Отменить заявку", "app:cancel")],
            ]
        ),
    )


@router.message(NewApplication.attachments, F.media_group_id)
async def on_application_attachment_album(
    message: Message, state: FSMContext
) -> None:
    await schedule_draft_attachment_album(message, state)


@router.message(NewApplication.attachments, F.document | F.photo)
async def on_application_attachment(message: Message, state: FSMContext) -> None:
    await process_attachment_batch([message], state)


@router.message(NewApplication.attachments)
async def on_application_attachment_other(message: Message, state: FSMContext) -> None:
    if (message.text or "").startswith("/"):
        return
    if message.text:
        await draft_track_msg(state, message)
        await consume_user_nav(message)
    app = await _draft_app(state)
    if app:
        from bot.application_attachments import attachments_kb, attachments_step_text
        await wizard.render(message, state, attachments_step_text(app, footnote='Пришлите фото или документ, затем нажмите «Продолжить».'), attachments_kb(app))


@router.callback_query(NewApplication.attachments, F.data.in_(("app:att:done", "app:att:skip")))
async def on_attachments_done(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    if data.get('draft_pending_albums'):
        return await callback.answer('Добавляем файлы альбома. Подождите немного и нажмите ещё раз.')
    app = await draft_access.read_draft(callback.from_user.id, data.get("app_id", ""))
    if app and app.detailed_form:
        from bot.application_details import required_attachments
        need = required_attachments(app)
        if len(app.draft_attachments or []) < need:
            return await callback.answer(f"Прикрепите не менее {need} файл(ов).", show_alert=True)
    await callback.answer()
    if not callback.message:
        return
    if app:
        _track_product(
            callback.from_user.id, "form_step_completed",
            attempt_id=app.id, screen_id="attachments",
            properties={"step_id": "attachments", "field_id": "attachments"},
        )
        _track_product(callback.from_user.id, "screen_opened", attempt_id=app.id, screen_id="confirm")
    await state.update_data(att_step_msg_id=None)
    await _show_confirm(callback.message, state)


@router.callback_query(NewApplication.confirm, F.data == "app:att:back")
async def on_attachments_back(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    data = await state.get_data()
    app = await draft_access.read_draft(callback.from_user.id, data.get("app_id", ""))
    if not app:
        await callback.message.edit_text("Черновик не найден.")  # type: ignore[union-attr]
        return
    await state.set_state(NewApplication.attachments)
    await send_attachments_prompt(callback.message, state, app.id)  # type: ignore[arg-type]


@router.callback_query(NewApplication.confirm, F.data == "app:submit")
async def submit_app(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    if data.get('draft_pending_albums'):
        return await callback.answer('Добавляем файлы альбома. Подождите немного и нажмите ещё раз.')
    app_id = data.get("app_id")
    if not app_id:
        await callback.answer("Ошибка", show_alert=True)
        return

    app = await draft_access.read_draft(callback.from_user.id, app_id)
    if not app or app.customer_telegram_id != callback.from_user.id:
        return await callback.answer("Заявка недоступна.", show_alert=True)
    if app.status != 'draft':
        return await callback.answer('Заявка уже отправлена.')
    _track_product(
        callback.from_user.id, "action_started",
        attempt_id=app.id, screen_id="confirm", action_id="submit_application",
        properties={"action_id": "submit_application"},
    )
    from bot.application_details import validate_application_details
    error = validate_application_details(app)
    if error:
        _track_product(
            callback.from_user.id, "action_failed",
            attempt_id=app.id, screen_id="confirm", action_id="submit_application",
            properties={"action_id": "submit_application", "error_code": "application_validation"},
        )
        _track_product(
            callback.from_user.id, "form_validation_error",
            attempt_id=app.id, screen_id="confirm",
            properties={"action_id": "submit_application", "error_code": "application_validation"},
        )
        if "срок" in error.lower():
            await state.update_data(draft_editing=True)
            if callback.message:
                await wizard.show_step(callback.message, state, app, 'customer_deadline', error='Срок устарел. Выберите новый срок, не раньше чем через 24 часа.')
        return await callback.answer(error, show_alert=True)
    await callback.answer("Отправляем заявку…")
    msg = callback.message
    if msg:
        try:
            await msg.edit_text(  # type: ignore[union-attr]
                "<b>Отправляем заявку</b>\n"
                "Прикрепляем материалы и передаём менеджеру — подождите немного.",
                reply_markup=None,
            )
        except TelegramBadRequest:
            pass

    app = await draft_access.submit_draft(app)
    if not app:
        _track_product(
            callback.from_user.id, "action_failed",
            attempt_id=app_id, screen_id="confirm", action_id="submit_application",
            properties={"action_id": "submit_application", "error_code": "submit_rejected"},
        )
        await state.clear()
        if msg:
            try:
                await msg.edit_text(  # type: ignore[union-attr]
                    "Не удалось отправить заявку. Попробуйте «Новая заявка» или /start."
                )
            except TelegramBadRequest:
                pass
        return

    _track_product(
        callback.from_user.id, "action_succeeded",
        attempt_id=app.id, screen_id="confirm", action_id="submit_application",
        properties={"action_id": "submit_application"},
    )
    await _finish_application_submission(callback, state, app, msg)


    await _notify_application_submitted(callback, app, msg.chat.id)


@router.callback_query(F.data == "cust:home")
async def customer_home(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _deny_unless_customer(callback):
        return
    current = await state.get_state()
    if current and current.startswith(
        ("NewApplication", "PaymentReceipt", "EditApplication")
    ):
        return await callback.answer(
            "Завершите или отмените текущее действие.", show_alert=True
        )
    uid = callback.from_user.id
    app_id = store.get_customer_active_dialog(uid)
    if app_id:
        await dismiss_customer_nav_on_chat_exit(
            callback.bot, callback.message.chat.id, uid, app_id
        )
    await _leave_customer_chat(uid, app_id, state)
    await restore_customer_main_menu(
        callback.bot, callback.message.chat.id, uid, notice="Выберите действие в меню."
    )
    await callback.answer()


@router.callback_query(F.data == "app:resume_draft")
async def resume_draft(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _deny_unless_customer(callback):
        return
    uid = callback.from_user.id
    drafts = [app for app in store.customer_applications(uid) if app.status == "draft"]
    if not drafts:
        return await callback.answer("Черновик не найден", show_alert=True)
    app = max(drafts, key=lambda item: item.created_at)
    await state.clear()
    await state.update_data(app_id=app.id, draft_cleanup_ids=[])
    await wizard.hide_main_menu(callback.message, state, uid)
    await _next_type_details(callback.message, state, app)
    await callback.answer()


def _customer_main_menu_nav(text: str | None) -> bool:
    if not text:
        return False
    if text in _CUSTOMER_CHAT_BLOCKED:
        return True
    return "Мои заявки" in text or text == "Сообщения" or text.startswith("Сообщения (")


def customer_payments_page(uid: int, page: int = 0):
    from bot.customer_payment_webapp import customer_payment_webapp_button
    from bot.quote_backfill import backfill_quote_fields
    changed = False
    for app in store.customer_applications(uid):
        changed = backfill_quote_fields(app, store) or changed
    if changed:
        store.save()
    pending = [app for app in store.customer_applications(uid)
               if app.status in {"quote_sent", "awaiting_requisites", "awaiting_payment", "payment_reported"}
               or store.has_open_payment_verify(app.id)]
    pending.sort(key=lambda app: app.created_at, reverse=True)
    page = max(0, min(page, max(0, (len(pending) - 1) // 8)))
    lines = [f"<b>Платежи · {len(pending)}</b>"]
    rows = []
    for app in pending[page * 8:(page + 1) * 8]:
        number = app.customer_number or app.id[:8]
        checking = store.has_open_payment_verify(app.id)
        status = ("Чек на проверке" if checking or app.status == "payment_reported"
                  else "Ожидаем реквизиты" if app.status == "awaiting_requisites"
                  else f"{app.amount_due() or 0:,.0f} ₽".replace(",", " "))
        label = f"№{number} · {(app.work_type_name or 'Заявка')[:45]} · {status}"
        button = customer_payment_webapp_button(app.id)
        if button:
            button.text = label
        else:
            button = InlineKeyboardButton(text=label, callback_data=f"cust:pay:req:{app.id[:8]}")
        rows.append([button])
    if not pending:
        lines.append("\nОжидающих оплаты заявок и платежей на проверке нет.")
    navigation = []
    if page:
        navigation.append(InlineKeyboardButton(text="Назад", callback_data=f"cust:payments:{page - 1}"))
    if (page + 1) * 8 < len(pending):
        navigation.append(InlineKeyboardButton(text="Далее", callback_data=f"cust:payments:{page + 1}"))
    if navigation:
        rows.append(navigation)
    rows.append([InlineKeyboardButton(text="На главную", callback_data="cust:home")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(F.text == "Оплата")
async def customer_payments(message: Message, state: FSMContext) -> None:
    if not _require_customer(message):
        return
    uid = message.from_user.id
    if await _customer_was_in_chat(state, uid):
        await _leave_customer_chat(uid, store.get_customer_active_dialog(uid), state)
    text, keyboard = customer_payments_page(uid)
    previous = store.get_customer_apps_list_mid(uid)
    if previous:
        try:
            await message.bot.delete_message(message.chat.id, previous)
        except TelegramBadRequest:
            pass
    sent = await message.answer(text, reply_markup=keyboard)
    store.set_customer_apps_list_mid(uid, sent.message_id)
    await consume_user_nav(message)


@router.callback_query(F.data.startswith("cust:payments:"))
async def customer_payments_navigation(callback: CallbackQuery) -> None:
    if not await _deny_unless_customer(callback):
        return
    page = callback.data.rsplit(":", 1)[-1]
    text, keyboard = customer_payments_page(callback.from_user.id, int(page) if page.isdigit() else 0)
    await callback.answer()
    try:
        await callback.message.edit_text(text, reply_markup=keyboard)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            raise


@router.message(F.func(lambda m: bool(m.text) and "Мои заявки" in m.text))
async def my_applications(message: Message, state: FSMContext) -> None:
    if not _require_customer(message):
        await message.answer("Доступно только заказчику.")
        return
    uid = message.from_user.id  # type: ignore[union-attr]
    was_in_chat = await _customer_was_in_chat(state, uid)
    app_id = store.get_customer_active_dialog(uid) or (
        (await state.get_data()).get("application_id")
    )
    if was_in_chat:
        await _leave_customer_chat(uid, app_id, state)
    await _discard_new_application_draft_on_menu(message, state)
    if message.bot:
        await clear_finish_dialog_plaque(
            message.bot, message.chat.id, uid, anchor=message
        )
    if message.bot:
        if was_in_chat and app_id:
            await drop_customer_chat_hint(
                message.bot, message.chat.id, uid, app_id
            )
        await _reply_apps_list(
            message, uid, mode="active", from_menu=True
        )
        await refresh_customer_main_menu_keyboard(
            message.bot, message.chat.id, uid, force=True
        )
    await consume_user_nav(message)


@router.message(F.text.in_({"Мои заказы", "Мои заказы · проверить"}))
async def my_orders(message: Message, state: FSMContext) -> None:
    if not _require_customer(message):
        await message.answer("Доступно только заказчику.")
        return
    uid = message.from_user.id  # type: ignore[union-attr]
    active = store.get_customer_active_dialog(uid)
    if active:
        await _leave_customer_chat(uid, active, state)
        if message.bot:
            await _customer_restore_main_menu_after_chat(message.bot, message.chat.id, uid, active)
    await _discard_new_application_draft_on_menu(message, state)
    if message.bot:
        from bot.customer_orders_list import send_customer_orders_list

        await send_customer_orders_list(
            message.bot, message.chat.id, uid, mode="active", page=0
        )
    await consume_user_nav(message)


@router.message(F.func(lambda m: bool(m.text) and (m.text in {"Почта", "Сообщения", "Сообщения от менеджера"} or m.text.startswith("Сообщения ("))))
async def manager_messages_redirect(message: Message, state: FSMContext) -> None:
    """Почта заказчика с непрочитанными сообщениями по работам."""
    if not _require_customer(message):
        return
    uid = message.from_user.id  # type: ignore[union-attr]
    active = store.get_customer_active_dialog(uid)
    if active:
        await _leave_customer_chat(uid, active, state)
        if message.bot:
            await _customer_restore_main_menu_after_chat(message.bot, message.chat.id, uid, active)
    await _discard_new_application_draft_on_menu(message, state)
    if message.bot:
        await _reply_apps_list(
            message, uid, mode="unread", from_menu=True
        )
    await consume_user_nav(message)

@router.callback_query(F.data.startswith("cust:olist"))
async def customer_orders_list_cb(
    callback: CallbackQuery, state: FSMContext
) -> None:
    if not await _deny_unless_customer(callback):
        return
    from bot.customer_orders_list import (
        navigate_customer_orders_list,
        parse_orders_list_callback,
    )

    data = callback.data or ""
    if data == "cust:olist":
        data = "cust:olist:active:0"
    parsed = parse_orders_list_callback(data)
    if not parsed:
        await callback.answer("Ошибка списка", show_alert=True)
        return
    mode, page = parsed
    await callback.answer()
    msg = callback.message
    if not msg or not msg.bot:
        return
    uid = callback.from_user.id
    was_in_chat = await _customer_was_in_chat(state, uid)
    app_id = store.get_customer_active_dialog(uid) or (
        (await state.get_data()).get("application_id")
    )
    if was_in_chat:
        await _leave_customer_chat(uid, app_id, state)
    await navigate_customer_orders_list(
        msg.bot,
        msg.chat.id,
        uid,
        mode,
        page,
        clicked_message_id=msg.message_id,
    )
    if was_in_chat:
        await _customer_restore_main_menu_after_chat(
            msg.bot, msg.chat.id, uid, app_id
        )
    else:
        await refresh_customer_main_menu_keyboard(
            msg.bot, msg.chat.id, uid, force=True
        )


@router.callback_query(F.data.startswith("cust:orderopen:"))
async def customer_open_order(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _deny_unless_customer(callback):
        return
    from bot.customer_dialogue import customer_order_kb, customer_order_screen

    prefix = (callback.data or "").split(":", 2)[2]
    order = store.find_order_by_id_prefix(prefix)
    if not order or order.customer_telegram_id != callback.from_user.id:
        await callback.answer("Не найдено", show_alert=True)
        return
    await callback.answer()
    msg = callback.message
    uid = callback.from_user.id
    was_in_chat = await _customer_was_in_chat(state, uid)
    app_id = order.application_id
    if was_in_chat:
        await _leave_customer_chat(uid, app_id, state)
    if msg:
        await msg.answer(
            customer_order_screen(order.id),
            reply_markup=customer_order_kb(order.id),
        )
    if was_in_chat and msg and msg.bot:
        await _customer_restore_main_menu_after_chat(
            msg.bot, msg.chat.id, uid, app_id
        )


@router.callback_query(F.data.startswith("cust:list"))
async def customer_list_page_cb(
    callback: CallbackQuery, state: FSMContext
) -> None:
    if not await _deny_unless_customer(callback):
        return
    data = callback.data or ""
    if data == "cust:list":
        data = "cust:list:active:0"
    if ":closed" in data or ":archive" in data:
        from bot.customer_orders_list import (
            navigate_customer_orders_list,
            parse_orders_list_callback,
        )

        redir = data.replace("cust:list", "cust:olist", 1)
        parsed_o = parse_orders_list_callback(redir)
        if not parsed_o:
            await callback.answer("Ошибка списка", show_alert=True)
            return
        mode, page = parsed_o
        await callback.answer()
        msg = callback.message
        if msg and msg.bot:
            uid = callback.from_user.id
            await navigate_customer_orders_list(
                msg.bot,
                msg.chat.id,
                uid,
                mode,
                page,
                clicked_message_id=msg.message_id,
            )
        return
    parsed = parse_list_callback(data)
    if not parsed:
        await callback.answer("Ошибка списка", show_alert=True)
        return
    mode, page = parsed
    await callback.answer()
    msg = callback.message
    if not msg or not msg.bot:
        return
    uid = callback.from_user.id
    was_in_chat = await _customer_was_in_chat(state, uid)
    app_id = store.get_customer_active_dialog(uid) or (
        (await state.get_data()).get("application_id")
    )
    if was_in_chat:
        await _leave_customer_chat(uid, app_id, state)
    await navigate_customer_apps_list(
        msg.bot,
        msg.chat.id,
        uid,
        mode,
        page,
        clicked_message_id=msg.message_id,
    )
    if was_in_chat:
        await _customer_restore_main_menu_after_chat(
            msg.bot, msg.chat.id, uid, app_id
        )
    else:
        await refresh_customer_main_menu_keyboard(
            msg.bot, msg.chat.id, uid, force=True
        )


@router.callback_query(F.data.startswith("cust:file:"))
async def customer_history_file(callback: CallbackQuery) -> None:
    if not await _deny_unless_customer(callback):
        return
    parts = callback.data.split(":", 3)
    if len(parts) != 4:
        return await callback.answer("Файл не найден", show_alert=True)
    app = store.find_by_id_prefix(parts[2])
    if not app or app.customer_telegram_id != callback.from_user.id:
        return await callback.answer("Файл недоступен", show_alert=True)
    row = store.inbox_row_by_msg_id(app.id, parts[3])
    if not row or not row.get("file_id"):
        return await callback.answer("Файл не найден", show_alert=True)
    await callback.answer("Открываем файл…")
    file_id = row["file_id"]
    kind = row.get("content_kind") or row.get("kind")
    try:
        if file_id.startswith("ufs:"):
            from aiogram.types import BufferedInputFile
            from bot.catalog_file_bytes import download_catalog_item_bytes
            from bot.manager_panel import file_catalog

            item = next(
                (
                    item
                    for item in file_catalog(store, app).values()
                    if item.get("file_id") == file_id
                ),
                None,
            )
            if not item:
                raise ValueError("File missing")
            raw, mime, name = await download_catalog_item_bytes(callback.bot, app, item)
            file_id = BufferedInputFile(raw, filename=name)
        if kind == "photo":
            await callback.bot.send_photo(callback.from_user.id, file_id)
        elif kind == "video":
            await callback.bot.send_video(callback.from_user.id, file_id)
        else:
            await callback.bot.send_document(callback.from_user.id, file_id)
    except Exception:
        log.exception("Customer file preview failed app=%s", app.id)
        await callback.message.answer(
            "Не удалось открыть файл. Попробуйте ещё раз или напишите менеджеру."
        )


@router.callback_query(F.data.startswith("cust:hist:"))
async def customer_history_page(callback: CallbackQuery, state: FSMContext) -> None:
    parts = callback.data.split(":")
    if len(parts) != 4:
        await callback.answer("Ошибка кнопки", show_alert=True)
        return
    prefix, page_s = parts[2], parts[3]
    try:
        page = int(page_s)
    except ValueError:
        await callback.answer("Ошибка страницы", show_alert=True)
        return
    if not await _deny_unless_customer(callback):
        return
    app = store.find_by_id_prefix(prefix)
    if not app or app.customer_telegram_id != callback.from_user.id:
        await callback.answer("Не найдено", show_alert=True)
        return
    uid = callback.from_user.id
    was_in_chat = await _customer_was_in_chat(state, uid)
    if was_in_chat:
        await _leave_customer_chat(uid, app.id, state)
    if page == 0 and callback.message and callback.message.bot:
        await dismiss_customer_notify(
            callback.message.bot,
            callback.message.chat.id,
            app.id,
        )
    await handle_history_callback(callback, app.id, page)
    if (
        was_in_chat
        and callback.message
        and callback.message.bot
    ):
        await _customer_restore_main_menu_after_chat(
            callback.message.bot,
            callback.message.chat.id,
            uid,
            app.id,
        )


async def _collapse_application_card(
    message: Message | None, application_id: str
) -> None:
    """Убрать 🔴 и блок «Новое сообщение» с карточки после выбора кнопки."""
    if not message or not message.text:
        return
    if not message.text.startswith("📋"):
        return
    try:
        await message.edit_text(
            customer_application_screen(application_id, just_opened=False),
            reply_markup=customer_app_kb(application_id),
        )
    except TelegramBadRequest:
        pass


async def _leave_customer_chat(
    uid: int, app_id: str | None, state: FSMContext
) -> None:
    store.clear_customer_active_dialog(uid)
    await state.clear()


async def _customer_was_in_chat(state: FSMContext, uid: int) -> bool:
    st = await state.get_state()
    return st == CustomerChatRoom.active.state or bool(
        store.get_customer_active_dialog(uid)
    )


async def _customer_restore_main_menu_after_chat(
    bot: Bot,
    chat_id: int,
    uid: int,
    app_id: str | None,
    *,
    anchor: Message | None = None,
) -> None:
    """Убрать reply-клавиатуру «🏁 Выйти из диалога» → главное меню заказчика."""
    if app_id:
        await drop_customer_chat_hint(bot, chat_id, uid, app_id)
    await refresh_customer_main_menu_keyboard(
        bot, chat_id, uid, anchor=anchor, force=True
    )


async def _purge_customer_chat_transcript(
    bot: Bot,
    chat_id: int,
    uid: int,
    app_id: str,
    state: FSMContext,
) -> None:
    await purge_chat_session_messages(bot, chat_id, state)
    await drop_customer_chat_hint(bot, chat_id, uid, app_id)


@router.callback_query(F.data.startswith("cust:open:"))
async def customer_open_app(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _deny_unless_customer(callback):
        return
    prefix = callback.data.split(":", 2)[2]
    app = store.find_by_id_prefix(prefix)
    if not app or app.customer_telegram_id != callback.from_user.id:
        await callback.answer("Не найдено", show_alert=True)
        return
    if app.status in store._TERMINAL_APP_STATUSES:
        tip = _closed_application_tip(app)
        await callback.answer(tip, show_alert=True)
        return
    screen = customer_application_screen(
        app.id,
        just_opened=True,
        preview_new_from_manager=app.customer_unread_manager > 0,
        unread_shown=max(0, app.customer_unread_manager - 1),
    )
    kb = customer_app_kb(app.id)
    await callback.answer()
    msg = callback.message
    uid = callback.from_user.id
    old_nav = store.get_customer_apps_list_mid(uid)
    if old_nav and old_nav != msg.message_id:
        await delete_message_ids(callback.bot, msg.chat.id, [old_nav])
    store.clear_customer_apps_list_mid(uid)
    was_in_chat = await _customer_was_in_chat(state, uid)
    if msg and msg.bot:
        await dismiss_customer_notify(
            msg.bot,
            msg.chat.id,
            app.id,  # type: ignore[union-attr]
            read_count=1,
        )
    data = await state.get_data()
    if (
        data.get("application_id") == app.id
        and data.get("chat_session_cleanup_ids")
        and msg
        and msg.bot
    ):
        await _purge_customer_chat_transcript(
            msg.bot,  # type: ignore[union-attr]
            msg.chat.id,  # type: ignore[union-attr]
            callback.from_user.id,
            app.id,
            state,
        )
    await _leave_customer_chat(callback.from_user.id, app.id, state)
    if msg and message_is_customer_notify(msg.text):
        msg = None
    if msg and (
        message_is_customer_application_card(msg.text)
        or message_is_customer_apps_list(msg.text)
        or message_is_customer_history(msg.text)
        or message_is_customer_chat_panel(msg.text)
        or message_is_customer_edit_menu(msg.text)
    ):
        try:
            await msg.edit_text(screen, reply_markup=kb)  # type: ignore[union-attr]
            store.pop_customer_chat_panel(callback.from_user.id, app.id)
            store.pop_customer_nav_orphan(callback.from_user.id, app.id)
            store.set_customer_apps_list_mid(callback.from_user.id, msg.message_id)
            await _restore_application_navigation(msg.bot, msg.chat.id, uid, app.id, was_in_chat)
            return
        except TelegramBadRequest:
            pass
    chat_id = msg.chat.id if msg else callback.message.chat.id  # type: ignore[union-attr]
    bot = callback.bot
    if msg and not message_is_customer_notify(msg.text):
        sent = await msg.answer(screen, reply_markup=kb)  # type: ignore[union-attr]
    else:
        sent = await bot.send_message(chat_id, screen, reply_markup=kb)
    store.set_customer_apps_list_mid(callback.from_user.id, sent.message_id)
    await _restore_application_navigation(bot, chat_id, uid, app.id, was_in_chat)


@router.callback_query(
    F.data.startswith("cust:edit:") & ~F.data.startswith("cust:editfld:")
)
async def customer_edit_menu(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _deny_unless_customer(callback):
        return
    await state.clear()
    prefix = callback.data.split(":", 2)[2]
    app = _editable_app(prefix, callback.from_user.id)
    if not app:
        await callback.answer("Редактирование недоступно", show_alert=True)
        return
    await callback.answer()
    store.mark_customer_read(app.id)
    screen = customer_edit_menu_text(app.id)
    kb = customer_edit_menu_kb(app.id)
    msg = callback.message
    if msg and message_replaceable_nav_screen(msg.text):
        try:
            await msg.edit_text(screen, reply_markup=kb)  # type: ignore[union-attr]
            return
        except TelegramBadRequest:
            pass
    await msg.answer(screen, reply_markup=kb)  # type: ignore[union-attr]


@router.callback_query(F.data.startswith("cust:editfld:"))
async def customer_edit_pick_field(
    callback: CallbackQuery, state: FSMContext
) -> None:
    if not await _deny_unless_customer(callback):
        return
    parts = callback.data.split(":")
    if len(parts) < 4:
        await callback.answer("Ошибка", show_alert=True)
        return
    field, prefix = parts[2], parts[3]
    app = _editable_app(prefix, callback.from_user.id)
    if not app:
        await callback.answer("Редактирование недоступно", show_alert=True)
        return
    await callback.answer()
    await state.update_data(app_id=app.id)
    if field == "topic":
        await state.set_state(EditApplication.topic)
        await callback.message.answer(  # type: ignore[union-attr]
            f"Текущая тема:\n<i>{escape_html(app.topic)}</i>\n\n"
            "Новая тема (3–500 символов):"
        )
        return
    if field == "desc":
        await state.set_state(EditApplication.description)
        await callback.message.answer(  # type: ignore[union-attr]
            f"Текущее описание:\n<i>{escape_html(app.description[:500])}</i>\n\n"
            "Новое описание / пожелания:"
        )
        return
    if field == "wt":
        await state.set_state(EditApplication.work_type)
        await callback.message.answer(  # type: ignore[union-attr]
            "Новый вид работы:",
            reply_markup=work_types_kb(),
        )
        return
    if field == "parts" and app.work_type_code not in ("thesis_higher", "thesis_spo"):
        return await callback.answer("Для этой услуги части не указываются.", show_alert=True)
    if field == "parts":
        await state.set_state(EditApplication.parts_count)
        await callback.message.answer(  # type: ignore[union-attr]
            "Сколько частей (глав)?",
            reply_markup=parts_count_kb(),
        )
        return
    await callback.answer("Неизвестное поле", show_alert=True)


@router.message(EditApplication.topic)
async def customer_edit_topic(message: Message, state: FSMContext) -> None:
    if not _require_customer(message):
        return
    topic = (message.text or "").strip()
    if len(topic) < 3:
        await message.answer("Слишком коротко. Введите тему:")
        return
    data = await state.get_data()
    app = store.applications.get(data.get("app_id", ""))
    if not app or not store.customer_can_edit_application(app.id, message.from_user.id):  # type: ignore[union-attr]
        await state.clear()
        await message.answer("Заявка недоступна для правки.")
        return
    old = app.topic
    app.topic = topic[:500]
    store.save()
    await state.clear()
    was = f"{old[:60]}…" if len(old) > 60 else old
    note = f"Изменена тема (было: {was})"
    await _notify_managers_application_edited(message.bot, app, note)
    await message.answer(
        "✓ Тема обновлена.",
        reply_markup=customer_app_kb(app.id),
    )
    await message.answer(customer_application_screen(app.id, just_opened=True))


@router.message(EditApplication.description)
async def customer_edit_description(message: Message, state: FSMContext) -> None:
    if not _require_customer(message):
        return
    text = (message.text or "—").strip()[:2000]
    data = await state.get_data()
    app = store.applications.get(data.get("app_id", ""))
    if not app or not store.customer_can_edit_application(app.id, message.from_user.id):  # type: ignore[union-attr]
        await state.clear()
        await message.answer("Заявка недоступна для правки.")
        return
    app.description = text
    store.save()
    await state.clear()
    await _notify_managers_application_edited(message.bot, app, "Изменено описание")
    await message.answer(
        "✓ Описание обновлено.",
        reply_markup=customer_app_kb(app.id),
    )
    await message.answer(customer_application_screen(app.id, just_opened=True))


@router.callback_query(EditApplication.work_type, F.data.startswith("wt:"))
async def customer_edit_work_type(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _deny_unless_customer(callback):
        return
    code = callback.data.split(":", 1)[1]
    if code == "cancel":
        await state.clear()
        await callback.message.edit_text("Правка отменена.")  # type: ignore[union-attr]
        await callback.answer()
        return
    wt = WT_BY_CODE.get(code)
    if not wt:
        await callback.answer("Неизвестный тип", show_alert=True)
        return
    data = await state.get_data()
    app = store.applications.get(data.get("app_id", ""))
    if not app or not store.customer_can_edit_application(app.id, callback.from_user.id):
        await state.clear()
        await callback.answer("Недоступно", show_alert=True)
        return
    old = app.work_type_name
    app.work_type_code = wt[0]
    app.work_type_name = wt[1]
    if not wt[2]:
        app.parts_count = 0
    store.save()
    await state.clear()
    note = f"Изменён вид работы (было: {old})"
    await _notify_managers_application_edited(callback.bot, app, note)
    await callback.answer("Сохранено")
    await callback.message.answer(  # type: ignore[union-attr]
        f"✓ Услуга: <b>{wt[1]}</b>",
        reply_markup=customer_app_kb(app.id),
    )
    await callback.message.answer(customer_application_screen(app.id, just_opened=True))  # type: ignore[union-attr]


@router.callback_query(EditApplication.parts_count, F.data.startswith("parts:"))
async def customer_edit_parts(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _deny_unless_customer(callback):
        return
    n = int(callback.data.split(":")[1])
    data = await state.get_data()
    app = store.applications.get(data.get("app_id", ""))
    if not app or not store.customer_can_edit_application(app.id, callback.from_user.id):
        await state.clear()
        await callback.answer("Недоступно", show_alert=True)
        return
    old = app.parts_count
    app.parts_count = n
    store.save()
    await state.clear()
    note = f"Изменено число частей (было: {old}, стало: {n})"
    await _notify_managers_application_edited(callback.bot, app, note)
    await callback.answer("Сохранено")
    await callback.message.edit_text(f"✓ Частей: {n}")  # type: ignore[union-attr]
    await callback.message.answer(  # type: ignore[union-attr]
        customer_application_screen(app.id, just_opened=True),
        reply_markup=customer_app_kb(app.id),
    )


@router.callback_query(F.data.startswith("cust:chat:exit:"))
async def customer_chat_exit_cb(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _deny_unless_customer(callback):
        return
    prefix = callback.data.split(":", 3)[3]
    app = store.find_by_id_prefix(prefix)
    if not app or app.customer_telegram_id != callback.from_user.id:
        await callback.answer("Не найдено", show_alert=True)
        return
    await callback.answer("Вы вышли из диалога")
    msg = callback.message
    data = await state.get_data()
    extras = [m for m in (data.get("nav_panel_mid"), data.get("nav_hint_mid")) if m]
    if msg.message_id:
        extras.append(msg.message_id)
    if msg.bot:  # type: ignore[union-attr]
        await _purge_customer_chat_transcript(
            msg.bot,  # type: ignore[union-attr]
            msg.chat.id,  # type: ignore[union-attr]
            callback.from_user.id,
            app.id,
            state,
        )
        await dismiss_customer_nav_on_chat_exit(
            msg.bot,  # type: ignore[union-attr]
            msg.chat.id,  # type: ignore[union-attr]
            callback.from_user.id,
            app.id,
            extra_message_ids=extras,
        )
        await restore_customer_main_menu(
            msg.bot,  # type: ignore[union-attr]
            msg.chat.id,  # type: ignore[union-attr]
            callback.from_user.id,
            anchor=msg,  # type: ignore[arg-type]
            notice=after_chat_menu_text(),
        )
    await _leave_customer_chat(callback.from_user.id, app.id, state)


@router.callback_query(F.data.startswith("cust:chat:"))
async def customer_chat_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _deny_unless_customer(callback):
        return
    if callback.data.startswith("cust:chat:exit:"):
        return
    if await state.get_state() == PaymentReceipt.waiting_file.state:
        await callback.answer("Сначала отправьте чек или отмените его загрузку", show_alert=True)
        return
    prefix = callback.data.split(":", 2)[2]
    app = store.find_by_id_prefix(prefix)
    if not app or app.customer_telegram_id != callback.from_user.id:
        await callback.answer("Не найдено", show_alert=True)
        return
    if store.get_customer_active_dialog(callback.from_user.id) == app.id:
        await callback.answer("Диалог уже открыт — см. карточку ниже")
    else:
        await callback.answer()
    msg = callback.message
    await _enter_customer_chat(
        msg, state, app, uid=callback.from_user.id
    )  # type: ignore[arg-type]
    if msg and msg.bot:  # type: ignore[union-attr]
        panel_mid = store.get_customer_chat_panel(callback.from_user.id, app.id)
        if (
            panel_mid
            and msg.message_id != panel_mid
            and message_is_customer_pick_app(msg.text)
        ):
            try:
                await msg.delete()
            except TelegramBadRequest:
                pass
            store.clear_customer_pick_app_mid(callback.from_user.id)
    await _collapse_application_card(msg, app.id)  # type: ignore[arg-type]


@router.callback_query(F.data.startswith("cust:msg:"))
async def customer_msg_legacy(callback: CallbackQuery, state: FSMContext) -> None:
    await customer_chat_start(callback, state)


@router.callback_query(F.data.startswith("cust:quote:ok:"))
async def customer_accept_quote(callback: CallbackQuery) -> None:
    if not await _deny_unless_customer(callback):
        return
    prefix = callback.data.split(":", 3)[3]
    app = store.find_by_id_prefix(prefix)
    if not app or app.customer_telegram_id != callback.from_user.id:
        await callback.answer("Не найдено", show_alert=True)
        return
    from bot.quote_backfill import backfill_quote_fields
    from bot.customer_payment_webapp import customer_quote_notify_kb
    if backfill_quote_fields(app, store):
        store.save()
    await callback.answer("Принятие цены больше не требуется. Откройте оплату.", show_alert=True)
    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=customer_quote_notify_kb(app.id))


@router.callback_query(F.data.startswith("cust:pay:req:"))
async def customer_pay_requisites(callback: CallbackQuery) -> None:
    if not await _deny_unless_customer(callback):
        return
    prefix = callback.data.split(":", 3)[3]
    app = store.find_by_id_prefix(prefix)
    if not app or app.customer_telegram_id != callback.from_user.id:
        await callback.answer("Не найдено", show_alert=True)
        return
    await callback.answer()
    req = app.customer_requisites()
    number = app.customer_number or app.id[:8]
    amount = app.amount_due()
    stage = f"Этап {app.current_stage + 1} из {len(app.payment_stages)}\n" if app.payment_stages else ""
    lines = [f"<b>Оплата · {escape_html(str(number))}</b>", escape_html(app.topic[:100]), stage]
    rows = []
    if amount:
        lines.append(f"К оплате <code>{amount}</code> ₽")
        rows.append([InlineKeyboardButton(text="Скопировать сумму", copy_text=CopyTextButton(text=str(amount)))])
    if req:
        lines.append("\n<b>Реквизиты</b>\n" + "\n".join(f"<code>{escape_html(line)}</code>" for line in req.splitlines() if line.strip()))
        if len(req) <= 256:
            rows.append([InlineKeyboardButton(text="Скопировать реквизиты", copy_text=CopyTextButton(text=req))])
    else:
        lines.append("Реквизиты ещё готовит менеджер.")
    comment = app.manager_panel.get("payment_comment", "")
    if comment:
        lines.append(escape_html(comment))
    lines.append("\nПосле перевода приложите чек скриншотом или документом. Менеджер проверит поступление денег.")
    if app.status == "awaiting_payment" and not store.has_open_payment_verify(app.id):
        rows.append([InlineKeyboardButton(text="Прикрепить чек", callback_data=f"cust:pay:ok:{app.id[:8]}")])
    rows.append([InlineKeyboardButton(text="Назад к работе", callback_data=f"cust:open:{app.id[:8]}")])
    await callback.message.edit_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(F.data.startswith("cust:pay:ok:"))
async def customer_pay_reported(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _deny_unless_customer(callback):
        return
    prefix = callback.data.split(":", 3)[3]
    app = store.find_by_id_prefix(prefix)
    if not app or app.customer_telegram_id != callback.from_user.id:
        await callback.answer("Не найдено", show_alert=True)
        return
    if app.status != "awaiting_payment":
        await callback.answer("Сейчас оплата не ожидается", show_alert=True)
        return
    if store.has_open_payment_verify(app.id):
        await callback.answer("Оплата уже на проверке", show_alert=True)
        return
    current_data = await state.get_data()
    if await state.get_state() == PaymentReceipt.waiting_file.state and current_data.get("payment_app_id") != app.id:
        await callback.answer("Завершите загрузку чека текущей работы или нажмите «Отмена»", show_alert=True)
        return
    await state.set_state(PaymentReceipt.waiting_file)
    await state.update_data(
        payment_app_id=app.id,
        payment_stage=app.current_stage,
        payment_receipt_version=app.payment_receipt_version,
    )
    await callback.answer("Приложите чек")
    msg = callback.message
    if msg and msg.bot:
        shown_unread_preview = bool(
            msg.text and "Новое сообщение" in msg.text
        )
        await dismiss_customer_notify(
            msg.bot,
            msg.chat.id,
            app.id,  # type: ignore[union-attr]
            read_count=1 if shown_unread_preview else 0,
        )
    cancel_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Отмена", callback_data="cust:pay:receipt:cancel"
                )
            ]
        ]
    )
    await callback.message.edit_text(  # type: ignore[union-attr]
        f"<b>Чек оплаты · {escape_html(str(app.customer_number or app.id[:8]))}</b>\n"
        f"{escape_html(app.topic[:100])}\n"
        f"Платёж {app.current_stage + 1} · <code>{app.amount_due()}</code> ₽\n\n"
        "Отправьте <b>один скриншот</b> или <b>документ</b> "
        "с чеком. Без файла оплата не будет передана менеджеру.",
        reply_markup=cancel_kb,
    )


@router.callback_query(F.data.startswith("cust:pay:pending:"))
async def customer_payment_pending(callback: CallbackQuery) -> None:
    prefix = callback.data.split(":", 3)[3]
    app = store.find_by_id_prefix(prefix)
    if app and store.has_open_payment_verify(app.id):
        text = "Чек отправлен. Менеджер проверяет оплату."
    else:
        text = "Статус оплаты уже изменился. Откройте заявку заново."
    await callback.answer(text, show_alert=True)


@router.callback_query(PaymentReceipt.waiting_file, F.data == "cust:pay:receipt:cancel")
async def customer_payment_receipt_cancel(
    callback: CallbackQuery, state: FSMContext
) -> None:
    await state.clear()
    await callback.answer("Отменено")
    if callback.message:
        await callback.message.edit_text(
            "Отправка чека отменена. Оплата не передана менеджеру."
        )


@router.message(PaymentReceipt.waiting_file, F.media_group_id)
async def customer_payment_receipt_album(message: Message) -> None:
    await message.answer(
        "Отправьте один чек отдельным фото или документом, без альбома."
    )


@router.message(PaymentReceipt.waiting_file, ~F.media_group_id, F.document | F.photo)
async def customer_payment_receipt(message: Message, state: FSMContext) -> None:
    uid = message.from_user.id  # type: ignore[union-attr]
    if store.get_role(uid) != "customer":
        return
    data = await state.get_data()
    app = store.applications.get(data.get("payment_app_id", ""))
    if not app or app.customer_telegram_id != uid or app.status != "awaiting_payment":
        await state.clear()
        await message.answer("Заявка больше не ожидает оплату.")
        return
    if app.payment_stages and (
        data.get("payment_stage") != app.current_stage
        or data.get("payment_receipt_version") != app.payment_receipt_version
    ):
        await state.clear()
        await message.answer("Платёж изменился. Откройте актуальную карточку заявки и приложите чек заново.")
        return
    document = message.document
    photo = message.photo[-1] if message.photo else None
    file_size = document.file_size if document else photo.file_size if photo else 0
    if attachment_too_large(file_size):
        await message.answer(
            f"Файл больше {settings.customer_max_file_mb} МБ. "
            "Отправьте сжатый скриншот или PDF меньшего размера."
        )
        return
    receipt = {
        "file_id": document.file_id if document else photo.file_id,
        "kind": "file" if document else "photo",
        "name": (document.file_name or "чек") if document else "скриншот чека",
        "size": file_size or 0,
        "at": utc_now_iso(),
    }
    updated = store.report_payment(app.id, receipt=receipt)
    if not updated:
        await state.clear()
        await message.answer("Оплата уже передана на проверку.")
        return
    from bot.customer_payment_report import finalize_payment_report

    await state.clear()
    await finalize_payment_report(message.bot, app, receipt, customer_telegram_id=uid)
    await refresh_customer_main_menu_keyboard(
        message.bot, message.chat.id, uid, force=True
    )


@router.message(PaymentReceipt.waiting_file)
async def customer_payment_receipt_other(message: Message) -> None:
    if (message.text or "").startswith("/"):
        return
    await message.answer(
        "Отправьте скриншот чека как <b>фото</b> или приложите "
        "<b>документ</b>. Текстом подтвердить оплату нельзя."
    )


@router.message(F.text == "Написать менеджеру")
async def write_manager_start(message: Message, state: FSMContext) -> None:
    await _discard_new_application_draft_on_menu(message, state)
    role = store.get_role(message.from_user.id)  # type: ignore[union-attr]
    if role not in ("customer", "executor"):
        await message.answer("Для этой роли используйте своё меню.")
        return
    uid = message.from_user.id  # type: ignore[union-attr]
    if message.bot:
        await clear_finish_dialog_plaque(
            message.bot, message.chat.id, uid, anchor=message
        )
    apps = store.submitted_customer_applications(uid)
    if not apps:
        drafts = [
            a
            for a in store.active_customer_applications(uid)
            if a.status == "draft"
        ]
        if drafts:
            await message.answer(
                "Сначала <b>отправьте заявку менеджеру</b>:\n"
                "«Новая заявка» → заполните шаги → «Отправить менеджеру».\n"
                "Переписка открывается после отправки."
            )
        else:
            await message.answer(
                "Пока нет заявки — менеджеру писать нельзя.\n"
                "Нажмите <b>«Новая заявка»</b>, оформите и отправьте."
            )
        return
    if len(apps) == 1:
        if message.bot:
            await purge_other_list_plaques(
                message.bot, message.chat.id, uid, keep=None
            )
        await _enter_customer_chat(message, state, apps[0], uid=uid)
        await consume_user_nav(message)
        return
    if message.bot:
        await purge_other_list_plaques(
            message.bot, message.chat.id, uid, keep=None, keep_pick_app=True
        )
    await state.set_state(WriteManager.pick_app)
    if message.bot:
        await _show_pick_app_plaque(
            message.bot, message.chat.id, uid, apps
        )
    await consume_user_nav(message)


@router.message(WriteManager.text)
async def write_manager_send(message: Message, state: FSMContext) -> None:
    role = store.get_role(message.from_user.id)  # type: ignore[union-attr]
    text = (message.text or "").strip()
    if len(text) < 2:
        await message.answer("Введите текст:")
        return
    uid = message.from_user.id  # type: ignore[union-attr]
    data = await state.get_data()
    submitted = store.submitted_customer_applications(uid)
    app_id = data.get("application_id")
    if not submitted:
        await state.clear()
        await message.answer(
            "Нет отправленной заявки — сообщение не передано.",
            reply_markup=main_menu_for_user(uid),
        )
        return
    if not app_id:
        if len(submitted) == 1:
            app_id = submitted[0].id
        else:
            await state.set_state(WriteManager.pick_app)
            if message.bot:
                await _show_pick_app_plaque(
                    message.bot,
                    message.chat.id,
                    uid,
                    submitted,
                    text=_PICK_APP_AGAIN,
                )
            return
    ok, ack = await deliver_customer_message(
        message.bot,
        user_id=uid,
        role=role or "customer",
        application_id=app_id,
        text=text,
        telegram_message_id=message.message_id,
    )
    await state.clear()
    kb = main_menu_for_user(uid) if role == "customer" else None
    await message.answer(
        ack if ok else f"Не отправлено: {ack}",
        reply_markup=kb,
    )


@router.message(F.text == "История переписки")
async def customer_chat_history(message: Message, state: FSMContext) -> None:
    uid = message.from_user.id
    if store.get_role(uid) != "customer":
        return
    app_id = store.get_customer_active_dialog(uid)
    app = store.applications.get(app_id)
    if not app or app.customer_telegram_id != uid:
        await consume_user_nav(message)
        return
    await consume_user_nav(message)
    panel_mid = store.pop_customer_chat_panel(uid, app.id)
    if panel_mid:
        await delete_message_ids(message.bot, message.chat.id, [panel_mid])
    await _leave_customer_chat(uid, app.id, state)
    await _customer_restore_main_menu_after_chat(
        message.bot, message.chat.id, uid, app.id
    )
    await send_or_edit_history(message, app.id, 0)


@router.message(F.text.in_({"🏁 Выйти из диалога", "Завершить переписку"}))
async def customer_chat_exit(message: Message, state: FSMContext) -> None:
    uid = message.from_user.id  # type: ignore[union-attr]
    if store.get_role(uid) != "customer":
        return
    data = await state.get_data()
    app_id = data.get("application_id") or store.get_customer_active_dialog(uid)
    state_name = await state.get_state()
    in_chat = bool(app_id) or state_name == CustomerChatRoom.active.state
    if not in_chat:
        await consume_user_nav(message)
        if message.bot:
            await restore_customer_main_menu(
                message.bot,
                message.chat.id,
                uid,
                anchor=message,
                notice=after_chat_menu_text(),
            )
        return
    extras = [
        m for m in (data.get("nav_panel_mid"), data.get("nav_hint_mid")) if m
    ]
    if message.bot:
        if app_id:
            await _purge_customer_chat_transcript(
                message.bot, message.chat.id, uid, app_id, state
            )
        if app_id:
            await dismiss_customer_nav_on_chat_exit(
                message.bot,
                message.chat.id,
                uid,
                app_id,
                extra_message_ids=extras,
            )
        else:
            await delete_message_ids(
                message.bot, message.chat.id, extras
            )
        await restore_customer_main_menu(
            message.bot,
            message.chat.id,
            uid,
            anchor=message,
            notice=after_chat_menu_text(),
        )
    await consume_user_nav(message)
    await _leave_customer_chat(uid, app_id, state)


@router.message(
    CustomerChatRoom.active,
    F.func(lambda m: _customer_main_menu_nav(getattr(m, "text", None))),
)
async def customer_chat_menu_guard(message: Message) -> None:
    await consume_user_nav(message)


def resolve_customer_dialog_app_id(uid: int, fsm_app_id: str | None = None) -> str | None:
    """Только FSM или явно открытый диалог — без догадок по единственной заявке."""
    if fsm_app_id and store.applications.get(fsm_app_id):
        return fsm_app_id
    return store.get_customer_active_dialog(uid)


async def _deliver_customer_chat_messages(
    messages: list[Message],
    *,
    app_id: str | None,
    uid: int,
    state: FSMContext | None = None,
) -> None:
    if not messages:
        return
    app_id = resolve_customer_dialog_app_id(uid, app_id)
    if not app_id:
        await messages[-1].answer(
            "Диалог не привязан к заявке. "
            "«Мои заявки» → заявка → «💬 Диалог с менеджером»."
        )
        return
    store.set_customer_active_dialog(uid, app_id)
    album_trim = ""
    cap = settings.customer_max_attachments_per_album
    if len(messages) > cap:
        album_trim = album_cap_message(cap, len(messages))
        messages = messages[:cap]

    deliverables: list[Message] = []
    for msg in messages:
        text, doc, photo = telegram_message_payload(msg)
        if not text and not doc and not photo:
            continue
        if text and text.startswith("/"):
            continue
        deliverables.append(msg)

    ok_quota, quota_err = check_customer_send_quota(uid, len(deliverables))
    anchor = messages[-1]
    if not ok_quota:
        err = await anchor.answer(quota_err)
        if state:
            await chat_track_msg(state, err)
        return

    sent = 0
    skipped = 0
    last_ack = ""
    last_fail = ""
    for msg in messages:
        deny = customer_disallowed_media_reason(msg)
        if deny:
            skipped += 1
            last_fail = deny
            continue
        text, doc, photo = telegram_message_payload(msg)
        if not text and not doc and not photo:
            skipped += 1
            continue
        if text and text.startswith("/"):
            continue
        if state:
            await chat_track_msg(state, msg)
        ok, ack = await deliver_customer_message(
            msg.bot,
            user_id=uid,
            role="customer",
            application_id=app_id,
            text=text,
            document=doc,
            photo=photo,
            telegram_message_id=msg.message_id,
        )
        if ok:
            sent += 1
            last_ack = ack
        else:
            skipped += 1
            last_fail = ack
    await _customer_chat_delivery_notice(app_id, sent, skipped, last_ack, album_trim, last_fail, anchor, state)


async def _dispatch_customer_chat(
    message: Message, state: FSMContext, *, album: bool
) -> None:
    uid = message.from_user.id  # type: ignore[union-attr]
    if not _customer_chat_session(uid):
        if _require_customer(message) or store.get_role(uid) == "manager":
            await message.answer(
                "Сначала роль <b>Заказчик</b> (Сменить роль), "
                "затем «Мои заявки» → 💬 Диалог."
            )
        return
    data = await state.get_data()
    app_id = resolve_customer_dialog_app_id(uid, data.get("application_id"))
    reply = message.reply_to_message
    if reply and reply.from_user and reply.from_user.is_bot:
        matched = next((row for row in store.manager_inbox
                        if row.get("customer_telegram_message_id") == reply.message_id
                        and row.get("customer_telegram_id") == uid), None)
        if matched:
            candidate = store.applications.get(matched.get("application_id"))
            if candidate and candidate.customer_telegram_id == uid:
                app_id = candidate.id

    if not app_id:
        apps = store.active_customer_applications(uid)
        if len(apps) > 1:
            await message.answer(
                "Несколько активных заявок — выберите, по какой пишете:",
                reply_markup=_pick_application_kb(apps),
            )
        else:
            await message.answer(
                "Чтобы отправить файл, откройте диалог:\n"
                "«Мои заявки» → заявка → <b>💬 Диалог с менеджером</b>."
            )
        return
    await state.set_state(CustomerChatRoom.active)
    await state.update_data(application_id=app_id, customer_id=uid)
    store.set_customer_active_dialog(uid, app_id)
    if album:

        async def on_batch(batch: list[Message]) -> None:
            await _deliver_customer_chat_messages(
                batch, app_id=app_id, uid=uid, state=state
            )

        schedule_media_group(message, on_batch)
        return
    try:
        await _deliver_customer_chat_messages(
            [message], app_id=app_id, uid=uid, state=state
        )
    except Exception:
        log.exception("customer chat deliver uid=%s app=%s", uid, app_id[:8])
        await message.answer(
            "Ошибка при отправке. Попробуйте ещё раз или по одному файлу."
        )


async def _reject_files_outside_dialog(message: Message, *, reason: str) -> None:
    await message.answer(
        f"Файл <b>не отправлен</b> менеджеру.\n{reason}\n"
        "Менеджеру вложения — только через "
        "<b>💬 Диалог с менеджером</b> в карточке заявки."
    )


@router.message(
    StateFilter(NewApplication),
    ~StateFilter(NewApplication.attachments),
    F.document | F.photo | F.media_group_id,
)
async def customer_files_during_new_app(message: Message) -> None:
    if not _require_customer(message):
        return
    await _reject_files_outside_dialog(
        message,
        reason="Сейчас оформляется <b>новая заявка</b> — завершите шаг или /cancel.",
    )


@router.message(
    StateFilter(EditApplication),
    F.document | F.photo | F.media_group_id,
)
async def customer_files_during_edit(message: Message) -> None:
    if not _require_customer(message):
        return
    await _reject_files_outside_dialog(
        message,
        reason="Сейчас режим <b>редактирования</b> — завершите или отмените (/cancel).",
    )


@router.message(
    StateFilter(WriteManager),
    F.document | F.photo | F.media_group_id,
)
async def customer_files_during_write(message: Message) -> None:
    uid = message.from_user.id  # type: ignore[union-attr]
    if store.get_role(uid) not in ("customer", "executor", None):
        return
    await _reject_files_outside_dialog(
        message,
        reason="Сейчас шаг <b>«Написать менеджеру»</b> — сначала текст или /cancel.",
    )


@router.message(F.chat.type == "private", F.voice | F.video_note)
async def customer_reject_voice_or_vnote(message: Message) -> None:
    """Голосовые и кружки не уходят менеджеру (ограничение бота, не Telegram)."""
    uid = message.from_user.id  # type: ignore[union-attr]
    if store.get_role(uid) == "manager":
        return
    reason = customer_disallowed_media_reason(message)
    if not reason:
        return
    await message.answer(reason)


@router.message(CustomerChatRoom.active, F.media_group_id)
async def customer_chat_album(message: Message, state: FSMContext) -> None:
    await _dispatch_customer_chat(message, state, album=True)


@router.message(CustomerChatRoom.active, ~F.media_group_id)
async def customer_chat_message(message: Message, state: FSMContext) -> None:
    await _dispatch_customer_chat(message, state, album=False)


@router.message(
    F.chat.type == "private",
    ~StateFilter(CustomerChatRoom.active),
    F.document | F.photo | F.media_group_id,
)
async def customer_chat_recover_files(message: Message, state: FSMContext) -> None:
    """После перезапуска бота FSM в памяти — восстановить диалог."""
    uid = message.from_user.id  # type: ignore[union-attr]
    if not _customer_chat_session(uid):
        return
    await _dispatch_customer_chat(
        message, state, album=bool(message.media_group_id)
    )


@router.message(
    ~StateFilter(CustomerChatRoom.active),
    F.text,
    ~F.text.in_(_CUSTOMER_CHAT_BLOCKED),
    ~F.text.in_(_OTHER_ROLE_MENU),
    ~F.func(lambda m: bool(m.text) and "Мои заявки" in m.text),
    ~F.text.startswith("/"),
    ~F.text.in_({"🏁 Выйти из диалога", "Завершить переписку"}),
    F.func(
        lambda m: store.get_role(m.from_user.id)  # type: ignore[union-attr]
        not in ("manager", "executor")
    ),
)
async def customer_chat_recover_text(message: Message, state: FSMContext) -> None:
    uid = message.from_user.id  # type: ignore[union-attr]
    if not store.get_customer_active_dialog(uid):
        return
    if not _customer_chat_session(uid):
        return
    await _dispatch_customer_chat(message, state, album=False)


@router.message(
    F.chat.type == "private",
    F.document | F.photo,
)
async def customer_private_attachment_hint(message: Message) -> None:
    """Вне диалога — подсказка, файл не уходит."""
    uid = message.from_user.id  # type: ignore[union-attr]
    if store.get_role(uid) == "manager":
        return
    await _reject_files_outside_dialog(
        message,
        reason="Вы <b>вне диалога</b> (меню, список заявок или карточка).",
    )


def _customer_review_order(callback: CallbackQuery, prefix: str, token: str):
    order = store.find_order_by_id_prefix(prefix)
    if (not order or not callback.from_user or order.customer_telegram_id != callback.from_user.id
            or order.status != "delivered" or any(d.get("status") == "open" for d in order.disputes)
            or not order.review_delivery_token or token != order.review_delivery_token):
        return None
    return order


@router.callback_query(F.data.startswith("cust:work:"))
async def customer_work_files(callback: CallbackQuery) -> None:
    if not await _deny_unless_customer(callback):
        return
    parts = (callback.data or "").split(":")
    order = _customer_review_order(callback, parts[2], parts[3]) if len(parts) == 4 else None
    if not order:
        return await callback.answer("Файлы недоступны для этой версии.", show_alert=True)
    from bot.manager_delivery_service import customer_delivery_slots, customer_opened_slots

    rows = store.submissions_for_order(order.id)
    latest = rows[-1] if rows else None
    slots = customer_delivery_slots(latest)
    if not latest or latest.get("status") != "accepted" or not slots:
        return await callback.answer("Переданные файлы не найдены. Напишите менеджеру.", show_alert=True)
    opened = customer_opened_slots(order)
    keyboard = [
        [
            InlineKeyboardButton(
                text=f"{'Просмотрено ·' if row['slot'] in opened else ''} {row['slot'] + 1}. {(row.get('name') or 'Файл')[:35]}",
                callback_data=f"cust:workfile:{order.id[:8]}:{parts[3]}:{row['slot']}",
            )
        ]
        for row in slots
    ]
    from bot.customer_acceptance import all_work_files_opened
    if all_work_files_opened(order, store):
        from bot.customer_acceptance import acceptance_keyboard
        keyboard.extend(acceptance_keyboard(order, store).inline_keyboard[1:])
    await callback.answer()
    await callback.message.answer("📂 <b>Файлы готовой работы</b>\nНажмите на файл, чтобы получить его в чате и проверить.", reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard))


@router.callback_query(F.data.startswith("cust:workfile:"))
async def customer_work_file(callback: CallbackQuery) -> None:
    if not await _deny_unless_customer(callback):
        return
    parts = (callback.data or "").split(":")
    order = _customer_review_order(callback, parts[2], parts[3]) if len(parts) == 5 else None
    if not order or not parts[4].isdigit():
        return await callback.answer("Файл недоступен.", show_alert=True)
    from bot.manager_delivery_service import customer_delivery_slots

    slot = int(parts[4])
    rows = store.submissions_for_order(order.id)
    latest = rows[-1] if rows else None
    slots = customer_delivery_slots(latest)
    item = next((row for row in slots if row.get("slot") == slot), None)
    if not latest or latest.get("status") != "accepted" or not item or not item.get("file_id"):
        return await callback.answer("Файл недоступен.", show_alert=True)
    try:
        if item.get("kind") == "photo":
            await callback.bot.send_photo(callback.from_user.id, item["file_id"])
        else:
            await callback.bot.send_document(callback.from_user.id, item["file_id"])
    except Exception:
        log.exception("Customer work file delivery failed for order %s", order.id[:8])
        return await callback.answer("Не удалось получить файл. Попробуйте ещё раз или напишите менеджеру.", show_alert=True)
    if not _customer_review_order(callback, parts[2], parts[3]):
        return await callback.answer("Статус заказа изменился. Откройте актуальную карточку.", show_alert=True)
    opened = set(order.review_opened_slots or [])
    opened.add(slot)
    order.review_opened_slots = sorted(opened)
    # Legacy field used by older cards/tests; keep it in sync with delivery slots.
    order.review_opened_indices = sorted(opened)
    delivered = {row["slot"] for row in slots}
    order.review_opened_token = parts[3] if delivered and delivered.issubset(set(order.review_opened_slots or [])) else None
    store.save()
    from bot.customer_acceptance import acceptance_keyboard
    await callback.answer("Файл отправлен")
    remaining = len(delivered - opened)
    text = f"Файл отправлен. Осталось открыть файлов: {remaining}." if remaining else "Все переданные файлы отправлены. Проверьте их и выберите действие ниже."
    await callback.message.answer(text, reply_markup=acceptance_keyboard(order, store))


@router.callback_query(F.data.startswith("cust:acceptwork:"))
async def customer_accept_work(callback: CallbackQuery) -> None:
    if not await _deny_unless_customer(callback):
        return
    parts = (callback.data or "").split(":")
    order = store.find_order_by_id_prefix(parts[2]) if len(parts) == 4 else None
    if not order or order.customer_telegram_id != callback.from_user.id or order.status != "delivered" or any(d.get("status") == "open" for d in order.disputes) or not order.review_delivery_token or parts[3] != order.review_delivery_token:
        await callback.answer("Приёмка недоступна.", show_alert=True)
        return
    from bot.customer_acceptance import all_work_files_opened
    if not all_work_files_opened(order, store):
        await callback.answer("Сначала откройте все файлы работы.", show_alert=True)
        return
    from bot.storage import utc_now_iso
    app = store.applications.get(order.application_id)
    staged = bool(app and app.payment_stages)
    if staged:
        updated, error = store.accept_order_stage(order.id)
    else:
        order.customer_accepted_at = utc_now_iso()
        updated, error = store.terminalize_order(order.id, status="closed")
    if not updated:
        order.customer_accepted_at = None
        await callback.answer(error or "Не удалось закрыть заказ", show_alert=True)
        return
    await callback.answer("Работа принята")
    if staged and app.manager_panel.get("settlement_per_stage"):
        from bot.executor_payout import notify_payout_started
        for payout in store.executor_payouts:
            if payout.get("order_id") == order.id and payout.get("status") != "paid":
                await notify_payout_started(callback.bot, order, payout)
    if staged and updated.status == "awaiting_stage_payment":
        from bot.customer_acceptance import notify_next_stage_payment
        await notify_next_stage_payment(callback.bot, app, store)
        return
    await callback.message.answer("✅ Работа принята. Спасибо! Заказ будет завершён после расчёта с исполнителем.")
    if not store.get_customer_active_dialog(callback.from_user.id):
        try:
            await refresh_customer_main_menu_keyboard(callback.bot, callback.from_user.id, callback.from_user.id, force=True)
        except Exception:
            log.exception("Customer menu refresh failed after acceptance")
    from bot.customer_acceptance import notify_close
    await notify_close(callback.bot, updated)


@router.callback_query(F.data.startswith("cust:revwork:"))
async def customer_request_revision(callback: CallbackQuery) -> None:
    if not await _deny_unless_customer(callback):
        return
    parts = (callback.data or "").split(":")
    order = store.find_order_by_id_prefix(parts[2]) if len(parts) == 4 else None
    if not order or order.customer_telegram_id != callback.from_user.id or order.status != "delivered" or any(d.get("status") == "open" for d in order.disputes) or not order.review_delivery_token or parts[3] != order.review_delivery_token:
        await callback.answer("Запрос правок недоступен.", show_alert=True)
        return
    from bot.customer_acceptance import all_work_files_opened
    if not all_work_files_opened(order, store):
        await callback.answer("Сначала откройте все файлы работы.", show_alert=True)
        return
    from bot.storage import utc_now_iso
    order.review_requested_at = utc_now_iso()
    from uuid import uuid4
    order.revision_events.append({"id": uuid4().hex[:8], "at": order.review_requested_at, "manager_pending": bool(order.manager_telegram_id), "executor_pending": bool(order.executor_telegram_id), "executor_id": order.executor_telegram_id})
    order.review_deadline_at = None
    order.review_notice_pending = False
    order.status = "in_progress"
    store.save()
    await callback.answer("Запрос правок зарегистрирован")
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="💬 Написать менеджеру", callback_data=f"cust:chat:{order.application_id[:8]}")]])
    await callback.message.answer("✏️ Запрос правок зарегистрирован. Опишите менеджеру, что нужно исправить. Заказ не будет закрыт автоматически.", reply_markup=kb)
    if not store.get_customer_active_dialog(callback.from_user.id):
        try:
            await refresh_customer_main_menu_keyboard(callback.bot, callback.from_user.id, callback.from_user.id, force=True)
        except Exception:
            log.exception("Customer menu refresh failed after revision request")
    from bot.executor_notify import retry_revision_notifications
    await retry_revision_notifications(callback.bot)


async def _draft_edit_fields(target, state, app):
    await state.update_data(draft_editing=True)
    await state.set_state(NewApplication.edit_fields)
    rows = [
        [wizard.button(wizard.LABELS[step], f"draft:step:{step}")]
        for step in wizard.steps(app)
        if step not in ("deadline_time", "attachments")
    ]
    rows += [
        [wizard.button("К проверке заявки", "draft:review")],
        [wizard.button("Отменить заявку", "app:cancel")],
    ]
    return await wizard.render(
        target,
        state,
        "<b>Изменить данные</b>\nВыберите поле. Остальные данные сохранятся.",
        InlineKeyboardMarkup(inline_keyboard=rows),
    )

async def _draft_manage_files(target, state, app):
    rows = [
        [
            wizard.button(
                f'Удалить {i + 1} · {att.get("name", "файл")[:35]}',
                f"draft:remove:{i}",
            )
        ]
        for i, att in enumerate(app.draft_attachments)
    ]
    rows += [
        [wizard.button("К материалам", "draft:step:attachments")],
        [wizard.button("Отменить заявку", "app:cancel")],
    ]
    return await wizard.render(
        target,
        state,
        "<b>Материалы</b>\nВыберите файл для удаления из заявки.",
        InlineKeyboardMarkup(inline_keyboard=rows),
    )

async def _draft_date_navigation(target, state, app, action, value, current):
    if action == "calendar" and current == "customer_deadline":
        try:
            month = (
                wizard.local_now().date().replace(day=1)
                if value == "current"
                else date.fromisoformat(value + "-01")
            )
            if not 2001 <= month.year <= 2099:
                return
        except ValueError:
            return
        return await wizard.render(
            target,
            state,
            "<b>Выберите дату сдачи</b>\nВремя выберем следующим шагом.",
            wizard.calendar_keyboard(month.year, month.month),
        )
    if action in ("days", "date") and current == "customer_deadline":
        try:
            if action == "days":
                if value not in ("3", "7", "14"):
                    return
                selected = wizard.local_now().date() + timedelta(days=int(value))
            else:
                selected = date.fromisoformat(value)
        except ValueError:
            return
        return await _draft_set_date(target, state, app, selected)


async def _restore_application_navigation(bot, chat_id, uid, app_id, was_in_chat):
    if not bot:
        return
    if was_in_chat:
        await _customer_restore_main_menu_after_chat(bot, chat_id, uid, app_id)
    else:
        await refresh_customer_main_menu_keyboard(bot, chat_id, uid, force=True)


async def _finish_application_submission(callback, state, app, msg):
    chat_id = msg.chat.id  # type: ignore[union-attr]
    if msg and msg.message_id:
        await draft_track_msg(state, msg)
    await purge_draft_flow_messages(callback.bot, chat_id, state)
    await state.clear()


async def _notify_application_submitted(callback, app, chat_id):
    if not split_mode():
        await commit_and_forward_draft_files(callback.bot, app)
    from bot.application_attachments import attachment_count_text

    att_line = f"Материалы — {attachment_count_text(app)}.\n\n"
    success_text = (
        f"<b>Заявка {escape_html(str(app.customer_number or app.id[:8]))} отправлена</b>\n"
        f"{escape_html(app.work_type_name)} — {escape_html(app.topic[:80])}\n\n"
        f"{att_line}"
        "Менеджер рассмотрит материалы и согласует с вами стоимость. Ответ придёт в этот бот."
    )
    await refresh_customer_main_menu_keyboard(
        callback.bot, chat_id, callback.from_user.id, force=True
    )
    menu_mid = store.get_customer_menu_anchor(callback.from_user.id)
    if menu_mid:
        store.clear_customer_menu_anchor(callback.from_user.id)
        await delete_message_ids(callback.bot, chat_id, [menu_mid])
    await callback.bot.send_message(
        chat_id,
        success_text,
        reply_markup=submit_success_kb(app.id),
    )
    if not split_mode():
        await _notify_managers_new_application(callback.bot, app)


async def _customer_chat_delivery_notice(app_id, sent, skipped, last_ack, album_trim, last_fail, anchor, state):
    if app_id:
        if sent == 0:
            reply = last_fail or batch_ack(
                app_id,
                sent=0,
                skipped=skipped,
                last_ack=last_ack,
                album_trim=album_trim,
            )
            bot_reply = await anchor.answer(reply)
            if state:
                await chat_track_msg(state, bot_reply)
        elif skipped or album_trim:
            notice = last_fail or f"Часть вложений не отправлена. Пропущено {skipped}."
            if album_trim:
                notice += f"\n{album_trim}"
            bot_reply = await anchor.answer(notice)
            if state:
                await chat_track_msg(state, bot_reply)
    elif sent == 0:
        await anchor.answer(
            "Текст, документ или фото. Для альбома подождите ~1 с."
        )


def _parse_draft_positions(text):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    pairs = [
        line.replace("—", "|")
        .replace("–", "|")
        .replace(" - ", "|")
        .split("|", 1)
        for line in lines
    ]
    if not 1 <= len(pairs) <= 5 or any(
        len(pair) != 2 or not all(item.strip() for item in pair)
        for pair in pairs
    ):
        raise ValueError("Нужно от 1 до 5 строк формата «Тема — дисциплина».")
    return [
        {"topic": pair[0].strip()[:200], "discipline": pair[1].strip()[:200]}
        for pair in pairs
    ]


async def _draft_confirm_deadline(target, state, app, deadline):
    app.customer_deadline_at = deadline
    await draft_access.save_draft(app)
    return await _draft_advance(target, state, app, "deadline_time")


def _closed_application_tip(app):
    order = store.order_for_application(app.id)
    return (
        "Заявка завершена — смотрите «Мои заказы» → Закрытые."
        if order
        else "Эта заявка больше не активна."
    )
