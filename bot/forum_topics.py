"""Супергруппа с темами: тема на каждую заявку, закрытие, лента «Общее»."""

from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest

from bot.config import settings
from bot.formatting import escape_html, short_time
from bot.storage import ApplicationDraft, store, utc_now_iso

log = logging.getLogger("forum")

# В супергруппах с темами id=1 — топик «General» / «Общее»
FORUM_INBOX_THREAD_ID = 1
_CLOSED_TOPIC_PREFIX = "закрыта · "


def forum_enabled() -> bool:
    return settings.forum_chat_id() is not None


def forum_topic_linked(app: ApplicationDraft) -> bool:
    chat_id = settings.forum_chat_id()
    return bool(chat_id and app.forum_thread_id and app.forum_chat_id == chat_id)


def topic_is_open(app: ApplicationDraft) -> bool:
    return forum_topic_linked(app) and not app.forum_topic_closed


def forum_topic_deep_link(app: ApplicationDraft) -> str | None:
    """Ссылка на тему в супергруппе (открывается через Telegram)."""
    if not app.forum_thread_id or not app.forum_chat_id:
        return None
    s = str(app.forum_chat_id)
    internal = s[4:] if s.startswith("-100") else s.lstrip("-")
    if not internal:
        return None
    return f"https://t.me/c/{internal}/{app.forum_thread_id}"


def forum_topic_live_title(app: ApplicationDraft) -> str:
    return f"{app.id[:8]} · {app.work_type_name}: {app.topic[:60]}"


def forum_topic_closed_title(app: ApplicationDraft) -> str:
    base = forum_topic_live_title(app)
    low = base.lower()
    if low.startswith("закрыта"):
        return base[:128]
    return f"{_CLOSED_TOPIC_PREFIX}{base}"[:128]


async def rename_forum_topic_as_closed(bot: Bot, app: ApplicationDraft) -> bool:
    if not forum_topic_linked(app):
        return False
    try:
        await bot.edit_forum_topic(
            chat_id=app.forum_chat_id,  # type: ignore[arg-type]
            message_thread_id=app.forum_thread_id,  # type: ignore[arg-type]
            name=forum_topic_closed_title(app),
        )
        return True
    except TelegramBadRequest as exc:
        log.warning("rename_forum_topic_closed app=%s: %s", app.id[:8], exc.message)
        return False
    except Exception:
        log.exception("rename_forum_topic_closed app=%s", app.id[:8])
        return False


async def open_forum_topic(bot: Bot, app: ApplicationDraft) -> bool:
    """Создать или повторно использовать тему заявки."""
    chat_id = settings.forum_chat_id()
    if not chat_id:
        return False
    if topic_is_open(app):
        return True
    if forum_topic_linked(app) and app.forum_topic_closed:
        return False
    title = forum_topic_live_title(app)
    try:
        topic = await bot.create_forum_topic(chat_id=chat_id, name=title[:128])
        app.forum_chat_id = chat_id
        app.forum_thread_id = topic.message_thread_id
        app.forum_topic_closed = False
        store.save()
        return True
    except TelegramBadRequest as exc:
        log.error(
            "create_forum_topic app=%s chat_id=%s: %s",
            app.id[:8],
            chat_id,
            exc.message,
        )
        return False
    except Exception:
        log.exception("create_forum_topic failed app=%s", app.id[:8])
        return False


async def close_forum_topic(bot: Bot, app: ApplicationDraft) -> bool:
    """Закрыть тему в Telegram; привязку в store сохраняем для переименования/удаления."""
    if not forum_topic_linked(app):
        return False
    if app.forum_topic_closed:
        return True
    chat_id = app.forum_chat_id
    thread_id = app.forum_thread_id
    await rename_forum_topic_as_closed(bot, app)
    try:
        await bot.close_forum_topic(
            chat_id=chat_id,  # type: ignore[arg-type]
            message_thread_id=thread_id,  # type: ignore[arg-type]
        )
    except TelegramBadRequest as exc:
        log.warning("close_forum_topic app=%s: %s", app.id[:8], exc.message)
    except Exception:
        log.exception("close_forum_topic failed app=%s", app.id[:8])
    app.forum_topic_closed = True
    store.save()
    return True


async def delete_forum_topic(bot: Bot, app: ApplicationDraft) -> tuple[bool, str | None]:
    """Удалить тему из списка Telegram; история в группе недоступна (журнал в боте остаётся)."""
    if not forum_topic_linked(app):
        return False, "Тема не привязана к заявке"
    chat_id = app.forum_chat_id
    thread_id = app.forum_thread_id
    try:
        await bot.delete_forum_topic(
            chat_id=chat_id,  # type: ignore[arg-type]
            message_thread_id=thread_id,  # type: ignore[arg-type]
        )
    except TelegramBadRequest as exc:
        log.warning("delete_forum_topic app=%s: %s", app.id[:8], exc.message)
        return False, exc.message
    except Exception:
        log.exception("delete_forum_topic failed app=%s", app.id[:8])
        return False, "Ошибка Telegram"
    app.forum_thread_id = None
    app.forum_chat_id = None
    app.forum_topic_closed = False
    store.save()
    return True, None


async def verify_forum_chat(bot: Bot) -> None:
    """Проверка при старте бота: id группы и членство."""
    chat_id = settings.forum_chat_id()
    if not chat_id:
        return
    try:
        chat = await bot.get_chat(chat_id)
        is_forum = getattr(chat, "is_forum", False)
        log.info(
            'Forum OK: группа «%s», id=%s, темы=%s',
            chat.title or "?",
            chat_id,
            "вкл" if is_forum else "ВЫКЛ (включите в настройках!)",
        )
        if not is_forum:
            log.warning("В группе должны быть включены Forum Topics (темы).")
        try:
            me = await bot.get_me()
            member = await bot.get_chat_member(chat_id, me.id)
            status = getattr(member, "status", "")
            log.info("Бот в группе: статус=%s", status)
            if status not in ("administrator", "creator"):
                log.warning(
                    "Для ответов в темах сделайте бота админом ИЛИ в @BotFather "
                    "выключите Group Privacy (Bot Settings → Group Privacy → Turn off)."
                )
        except TelegramBadRequest:
            pass
    except TelegramBadRequest as exc:
        log.error(
            "MANAGER_FORUM_CHAT_ID=%s неверен или бот не в группе: %s\n"
            "Добавьте бота в супергруппу и в группе отправьте /forumid",
            chat_id,
            exc.message,
        )


async def post_inbox_notification(
    bot: Bot, html: str, *, reply_to_message_id: int | None = None
) -> int | None:
    """Короткая карточка в топик «Общее» — без создания темы заявки."""
    chat_id = settings.forum_chat_id()
    if not chat_id:
        return None
    try:
        msg = await bot.send_message(
            chat_id,
            html,
            message_thread_id=FORUM_INBOX_THREAD_ID,
            reply_to_message_id=reply_to_message_id,
        )
        return msg.message_id
    except TelegramBadRequest as exc:
        log.warning("post_inbox_notification: %s", exc.message)
        try:
            msg = await bot.send_message(
                chat_id, html, reply_to_message_id=reply_to_message_id
            )
            return msg.message_id
        except Exception:
            return None
    except Exception:
        log.exception("post_inbox_notification failed")
        return None


def inbox_new_application_html(app: ApplicationDraft) -> str:
    return (
        f"🆕 <b>Новая заявка</b> <code>{app.id[:8]}</code>\n"
        f"{escape_html(app.work_type_name)} — {escape_html(app.topic[:80])}\n"
        f"Клиент tg:<code>{app.customer_telegram_id}</code>\n"
        f"Вложений к заявке: <b>{len(app.draft_attachments)}</b>\n"
        f"<i>Описание, файлы и переписка — в теме заявки.</i>"
    )


def inbox_application_closed_html(app: ApplicationDraft) -> str:
    had_forum_topic = forum_topic_linked(app)
    topic_line = (
        "<i>Тема в группе: переименована «закрыта ·» и закрыта.</i>"
        if had_forum_topic
        else "<i>Тема не создавалась — обработка только в боте («📜 История»).</i>"
    )
    if app.status == "cancelled":
        head = f"🚫 <b>Заявка отменена</b> <code>{app.id[:8]}</code>"
        tail = "<i>У заказчика — в списке «Закрытые».</i>"
    else:
        head = f"✅ <b>Заявка выполнена</b> <code>{app.id[:8]}</code>"
        tail = "<i>У заказчика — в списке «Закрытые».</i>"
    return (
        f"{head}\n"
        f"{escape_html(app.work_type_name)} — {escape_html(app.topic[:80])}\n"
        f"Клиент tg:<code>{app.customer_telegram_id}</code>\n"
        f"{topic_line}\n"
        f"{tail}"
    )


async def forum_inbox_new_application(bot: Bot, app: ApplicationDraft) -> None:
    mid = await post_inbox_notification(bot, inbox_new_application_html(app))
    if mid:
        app.forum_inbox_message_id = mid
        store.save()


def inbox_application_claimed_html(
    app: ApplicationDraft, manager_id: int, claimed_at: str
) -> str:
    ts = short_time(claimed_at) or claimed_at[:16]
    return (
        f"✋ <b>Взято в работу</b> <code>{app.id[:8]}</code>\n"
        f"{escape_html(app.work_type_name)} — {escape_html(app.topic[:80])}\n"
        f"Клиент tg:<code>{app.customer_telegram_id}</code>\n"
        f"Менеджер tg:<code>{manager_id}</code> · <i>{ts}</i>\n"
        f"<i>Переписка — тема в группе или «Чат в боте».</i>"
    )


async def _update_inbox_card(
    bot: Bot,
    app: ApplicationDraft,
    body: str,
    *,
    log_label: str,
) -> None:
    if not forum_enabled():
        return
    chat_id = settings.forum_chat_id()
    mid = app.forum_inbox_message_id
    if mid and chat_id:
        try:
            await bot.edit_message_text(body, chat_id=chat_id, message_id=mid)
            return
        except TelegramBadRequest as exc:
            log.warning("edit inbox %s app=%s: %s", log_label, app.id[:8], exc.message)
    new_mid = await post_inbox_notification(
        bot, body, reply_to_message_id=mid if mid else None
    )
    if new_mid and not mid:
        app.forum_inbox_message_id = new_mid
        store.save()


async def notify_inbox_application_claimed(
    bot: Bot,
    app: ApplicationDraft,
    manager_id: int,
    *,
    claimed_at: str | None = None,
) -> None:
    """Карточка в «Общее» → «Взято в работу»."""
    at = claimed_at or utc_now_iso()
    body = inbox_application_claimed_html(app, manager_id, at)
    await _update_inbox_card(bot, app, body, log_label="claimed")


async def notify_inbox_application_closed(bot: Bot, app: ApplicationDraft) -> None:
    """Обновить карточку в «Общее» или ответом под ней."""
    body = inbox_application_closed_html(app)
    await _update_inbox_card(bot, app, body, log_label="closed")


async def send_to_forum(
    bot: Bot,
    app: ApplicationDraft,
    html: str,
    *,
    create_if_missing: bool = False,
) -> bool:
    if not topic_is_open(app):
        if not create_if_missing or not await open_forum_topic(bot, app):
            return False
    try:
        await bot.send_message(
            app.forum_chat_id,
            html,
            message_thread_id=app.forum_thread_id,
        )
        return True
    except Exception:
        log.exception("send_to_forum failed app=%s", app.id[:8])
        return False


async def post_forum_manager_reply_anchor(bot: Bot, app: ApplicationDraft) -> None:
    """Подсказка менеджеру о доставке текста из темы клиенту."""
    if not topic_is_open(app):
        return
    await send_to_forum(
        bot,
        app,
        "👔 <b>Ответ клиенту</b>\n"
        "Пишите текст в этой теме — бот перешлёт его клиенту.\n"
        "<i>В «Общее» клиенту не пишите. Group Privacy у бота должна "
        "быть выключена; при включённой используйте reply на сообщение бота.</i>",
    )


async def post_application_opened(bot: Bot, app: ApplicationDraft) -> None:
    parts = f"\nЧастей: {app.parts_count}" if app.parts_count else ""
    body = (
        f"🆕 <b>Заявка</b> <code>{app.id[:8]}</code>\n"
        f"{escape_html(app.work_type_name)} — {escape_html(app.topic)}\n"
        f"Клиент tg:<code>{app.customer_telegram_id}</code>\n"
        f"Описание: {escape_html((app.description or '—')[:500])}{parts}"
    )
    await send_to_forum(bot, app, body)
    await post_forum_manager_reply_anchor(bot, app)


async def ensure_application_forum_topic(bot: Bot, app: ApplicationDraft) -> bool:
    """Гарантировать тему заявки и наполнить её при первом создании."""
    if not forum_enabled() or store.forum_should_close(app.status):
        return False
    had_topic = topic_is_open(app)
    if not had_topic and not await open_forum_topic(bot, app):
        return False
    if not had_topic:
        await post_application_opened(bot, app)
    return topic_is_open(app)


async def post_application_edited(
    bot: Bot, app: ApplicationDraft, note: str
) -> None:
    parts = f"\nЧастей: {app.parts_count}" if app.parts_count else ""
    body = (
        f"✏️ <b>Клиент изменил заявку</b> <code>{app.id[:8]}</code>\n"
        f"{escape_html(note)}\n\n"
        f"{escape_html(app.work_type_name)} — {escape_html(app.topic)}\n"
        f"Описание: {escape_html((app.description or '—')[:500])}{parts}"
    )
    if await send_to_forum(bot, app, body, create_if_missing=False):
        return
    await post_inbox_notification(bot, body)


async def post_client_message(
    bot: Bot, app: ApplicationDraft, customer_id: int, text: str
) -> bool:
    if not topic_is_open(app):
        return False
    msg = (
        f"👤 <b>Клиент</b> tg:<code>{customer_id}</code>\n"
        f"{escape_html(text)}\n\n"
        f"<i>↳ Ответьте в этой теме — текст уйдёт клиенту в боте.</i>"
    )
    return await send_to_forum(bot, app, msg)


async def route_client_message_to_forum(
    bot: Bot, app: ApplicationDraft, customer_id: int, text: str
) -> bool:
    """Доставить сообщение клиента в тему, восстановив её для старых заявок."""
    if not forum_enabled():
        return False
    if store.forum_should_close(app.status):
        return False
    if not await ensure_application_forum_topic(bot, app):
        return False
    return await post_client_message(bot, app, customer_id, text)


async def post_manager_mirror(bot: Bot, app: ApplicationDraft, manager_id: int, text: str) -> None:
    if not topic_is_open(app):
        return
    msg = f"👔 <b>Менеджер</b> tg:<code>{manager_id}</code> (из бота)\n{escape_html(text)}"
    await send_to_forum(bot, app, msg)


async def on_application_terminal(
    bot: Bot, app: ApplicationDraft, *, manager_id: int | None = None
) -> None:
    if not store.forum_should_close(app.status):
        return
    from bot.customer_notify import notify_customer_manager_reply

    await notify_inbox_application_closed(bot, app)
    await close_forum_topic(bot, app)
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
