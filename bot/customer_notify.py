"""Уведомления заказчику: одна плашка 📬 на заявку (edit), badge на клавиатуре."""

from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.formatting import escape_html
from bot.reply_menu import refresh_customer_menu_badge
from bot.storage import ApplicationDraft, store

log = logging.getLogger("customer_notify")

_KIND_TITLE_ONE = {
    "message": "Новое сообщение от менеджера",
    "quote": "Менеджер согласовал цену",
}

_PREVIEW_MAX = 2
_PREVIEW_CHARS = 140


async def dismiss_customer_notify(
    bot: Bot,
    chat_id: int,
    application_id: str,
    *,
    read_count: int | None = None,
) -> int | None:
    """Удалить пуш 📬 и отметить показанные реплики прочитанными."""
    app = store.applications.get(application_id)
    if not app:
        store.mark_customer_read(application_id, count=read_count)
        await refresh_customer_menu_badge(bot, chat_id, chat_id)
        return None
    mid = app.customer_notify_message_id
    if mid:
        try:
            await bot.delete_message(chat_id=chat_id, message_id=int(mid))
        except TelegramBadRequest as exc:
            log.debug("dismiss notify mid=%s: %s", mid, exc.message)
    uid = app.customer_telegram_id
    store.mark_customer_read(application_id, count=read_count)
    await refresh_customer_menu_badge(bot, chat_id, uid)
    return mid


async def _refresh_menu_badge_for_customer(bot: Bot, app: ApplicationDraft) -> None:
    uid = app.customer_telegram_id
    if store.get_role(uid) != "customer":
        return
    await refresh_customer_menu_badge(bot, uid, uid)


def customer_open_kb(application_id: str) -> InlineKeyboardMarkup:
    p = application_id[:8]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Открыть работу", callback_data=f"cust:open:{p}")],
            [
                InlineKeyboardButton(
                    text=f"Ответить по {p}", callback_data=f"cust:chat:{p}"
                ),
                InlineKeyboardButton(
                    text="Мои заявки", callback_data="cust:list:active:0"
                ),
            ],
        ]
    )


def _should_push_customer(app: ApplicationDraft, manager_id: int | None) -> bool:
    """Не слать пуш, если роль не заказчик (кроме теста same-account + customer)."""
    cid = app.customer_telegram_id
    if manager_id is not None and manager_id == cid:
        return False
    role = store.get_role(cid)
    if role is not None and role != "customer":
        return False
    return True


def _show_notify_plaque(
    app: ApplicationDraft, manager_id: int | None
) -> tuple[bool, bool]:
    """
    (показать плашку, тестовый режим one-account).
    B: одна плашка на заявку; A: если плашки нет — остаётся badge на клавиатуре.
    """
    cid = app.customer_telegram_id
    same_account = manager_id is not None and manager_id == cid
    if _should_push_customer(app, manager_id):
        return True, False
    if same_account and store.get_role(cid) == "customer":
        return True, True
    return False, same_account


def _row_preview(row: dict) -> str:
    kind = row.get("content_kind", "text")
    if kind in ("file", "photo"):
        return "📎 Вложение"
    text = (row.get("text") or "").strip()
    if not text:
        return ""
    return text[:_PREVIEW_CHARS]


def _unread_manager_previews(application_id: str, unread_n: int) -> list[str]:
    conv = store.conversation_for_application(application_id, limit=None)
    mgr = [r for r in conv if r.get("who") == "manager"]
    take = min(_PREVIEW_MAX, unread_n) if unread_n > 0 else _PREVIEW_MAX
    if take <= 0:
        take = 1
    tail = mgr[-take:]
    lines: list[str] = []
    for row in tail:
        line = _row_preview(row)
        if line:
            lines.append(line)
    return lines


def _notify_body(
    app: ApplicationDraft,
    *,
    kind: str,
    n: int,
    hint: str | None,
    test_mode: bool = False,
) -> str:
    if n > 1:
        title = f"{n} новых от менеджера"
    else:
        title = _KIND_TITLE_ONE.get(kind, "Новое от менеджера")
    body = (
        f"<b>Сообщение по работе · {escape_html(str(app.customer_number or app.id[:8]))}</b>\n"
        f"{title}\n"
        f"Заявка <code>{app.id[:8]}</code>\n"
        f"{escape_html(app.work_type_name)} — {escape_html(app.topic[:90])}\n"
    )
    if test_mode:
        body += (
            "\n<i>Тест: один Telegram и для заказчика, и для менеджера.</i>\n"
        )
    if hint and kind == "quote":
        body += f"\n{escape_html(hint[:200])}\n"

    previews = _unread_manager_previews(app.id, n)
    if previews:
        if n > 1:
            body += "\n<b>Последние:</b>\n"
        else:
            body += "\n"
        for line in previews:
            body += f"• {escape_html(line)}\n"
        if n > len(previews):
            extra = n - len(previews)
            body += f"<i>Ещё {extra} — в 📜 Переписка.</i>\n"
    else:
        body += "\n<i>Текст — в 📜 Переписка или в карточке заявки.</i>\n"

    return body


async def _upsert_notify_plaque(
    bot: Bot, app: ApplicationDraft, body: str, kb: InlineKeyboardMarkup
) -> bool:
    chat_id = app.customer_telegram_id
    mid = app.customer_notify_message_id
    if mid:
        try:
            await bot.edit_message_text(
                body,
                chat_id=chat_id,
                message_id=mid,
                reply_markup=kb,
            )
            await _refresh_menu_badge_for_customer(bot, app)
            return True
        except TelegramBadRequest as exc:
            log.debug("notify edit failed app=%s: %s", app.id[:8], exc.message)
            app.customer_notify_message_id = None
            store.save()
    try:
        sent = await bot.send_message(chat_id, body, reply_markup=kb)
        app.customer_notify_message_id = sent.message_id
        store.save()
        await _refresh_menu_badge_for_customer(bot, app)
        return True
    except Exception as exc:
        log.warning(
            "notify send failed app=%s customer=%s: %s", app.id[:8], chat_id, exc
        )
        await _refresh_menu_badge_for_customer(bot, app)
        return False


async def notify_customer_manager_reply(
    bot: Bot,
    app: ApplicationDraft,
    *,
    kind: str = "message",
    hint: str | None = None,
    manager_id: int | None = None,
) -> bool:
    """
    Одна плашка на заявку, пока не прочитано (edit). Счётчик + превью последних реплик.
    """
    n = store.bump_customer_unread(app.id)
    app = store.applications.get(app.id) or app
    show_plaque, test_mode = _show_notify_plaque(app, manager_id)

    if not show_plaque:
        await _refresh_menu_badge_for_customer(bot, app)
        return False

    body = _notify_body(app, kind=kind, n=n, hint=hint, test_mode=test_mode)
    if kind == "quote" and app.status in {"awaiting_payment", "quote_sent"}:
        from bot.customer_payment_webapp import customer_quote_notify_kb

        kb = customer_quote_notify_kb(app.id, accept_quote=app.status == "quote_sent")
    else:
        kb = customer_open_kb(app.id)
    return await _upsert_notify_plaque(bot, app, body, kb)


async def notify_customer_application_terminal(
    bot: Bot,
    app: ApplicationDraft,
    *,
    manager_id: int | None = None,
) -> None:
    """Сообщить заказчику о завершении или отмене заявки."""
    if app.status == "closed":
        hint = "Заявка выполнена и закрыта. Новый заказ — «Новая заявка»."
    elif app.status == "cancelled":
        hint = "Заявка отменена менеджером. Можно оформить новую."
    else:
        return
    try:
        await notify_customer_manager_reply(
            bot,
            app,
            kind="message",
            hint=hint,
            manager_id=manager_id,
        )
    except Exception:
        log.exception("terminal notify customer app=%s", app.id[:8])
