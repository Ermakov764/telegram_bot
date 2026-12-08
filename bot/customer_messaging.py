"""Исходящие сообщения заказчика менеджеру (текст и файлы)."""

from __future__ import annotations

from aiogram import Bot
from aiogram.types import Document, Message, PhotoSize

from bot.config import settings
from bot.customer_limits import attachment_too_large, consume_customer_send_quota
from bot.telegram_pace import pace_telegram_api
from bot.customer_dialogue import CLIENT_MESSAGE_SOFT_LIMIT
from bot.formatting import escape_html
from bot.forum_topics import (
    ensure_application_forum_topic,
    forum_enabled,
    route_client_message_to_forum,
    topic_is_open,
)
from bot.keyboards import manager_open_kb
from bot.manager_delivery import (
    mirror_customer_files_to_manager_dm,
    mirror_customer_text_to_manager_dm,
)
from bot.storage import new_conversation_msg_id, store, utc_now_iso


def _file_caption(doc: Document) -> str:
    name = doc.file_name or "файл"
    size = doc.file_size or 0
    kb = f" · {size // 1024} КБ" if size else ""
    return f"📎 {name}{kb}"


def _photo_caption(photo: PhotoSize, *, user_caption: str | None) -> str:
    if user_caption and user_caption.strip():
        return user_caption.strip()[:4000]
    size = photo.file_size or 0
    kb = f" · {size // 1024} КБ" if size else ""
    return f"📎 фото{kb}"


def _mirror_files_to_managers() -> bool:
    return mirror_customer_files_to_manager_dm()


async def _forward_attachment(
    bot: Bot,
    *,
    app,
    application_id: str,
    app_line: str,
    body: str,
    file_id: str,
    content_kind: str,
) -> None:
    sent_to_forum = False
    if forum_enabled() and topic_is_open(app) and app.forum_chat_id and app.forum_thread_id:
        try:
            await pace_telegram_api()
            if content_kind == "photo":
                await bot.send_photo(
                    app.forum_chat_id,
                    file_id,
                    message_thread_id=app.forum_thread_id,
                    caption=escape_html(body[:900]),
                )
            else:
                await bot.send_document(
                    app.forum_chat_id,
                    file_id,
                    message_thread_id=app.forum_thread_id,
                    caption=escape_html(body[:900]),
                )
            sent_to_forum = True
        except Exception:
            pass

    should_fallback_to_dm = forum_enabled() and not sent_to_forum
    if not _mirror_files_to_managers() and not should_fallback_to_dm:
        return

    for mid in settings.manager_ids():
        if mid == app.customer_telegram_id:
            continue
        cap = f"💬 <b>Клиент</b>{app_line}\n{escape_html(body[:500])}"
        try:
            await pace_telegram_api()
            if content_kind == "photo":
                await bot.send_photo(
                    mid,
                    file_id,
                    caption=cap,
                    reply_markup=manager_open_kb(application_id),
                )
            else:
                await bot.send_document(
                    mid,
                    file_id,
                    caption=cap,
                    reply_markup=manager_open_kb(application_id),
                )
        except Exception:
            pass


async def deliver_customer_message(
    bot: Bot,
    *,
    user_id: int,
    role: str,
    application_id: str | None,
    text: str | None = None,
    document: Document | None = None,
    photo: PhotoSize | None = None,
    telegram_message_id: int | None = None,
) -> tuple[bool, str]:
    """
    Возврат (ok, короткий ack для заказчика).
    """
    if not application_id:
        return (
            False,
            "Сообщение не отправлено: откройте «Мои заявки» → заявка → "
            "«💬 Диалог с менеджером».",
        )

    app = store.applications.get(application_id)
    if not app:
        return False, "Заявка не найдена."

    if document and attachment_too_large(document.file_size):
        return (
            False,
            f"Файл больше {settings.customer_max_file_mb} МБ — "
            "разбейте или отправьте ссылкой менеджеру.",
        )
    if photo and attachment_too_large(photo.file_size):
        return (
            False,
            f"Фото больше {settings.customer_max_file_mb} МБ — сожмите или документом.",
        )

    if document and not text and not photo:
        body = _file_caption(document)
        kind = "file"
        file_id = document.file_id
    elif photo and not document:
        body = _photo_caption(photo, user_caption=text)
        kind = "photo"
        file_id = photo.file_id
    else:
        body = (text or "").strip()
        if len(body) < 1 and not document and not photo:
            return False, "Пустое сообщение"
        kind = "text"
        file_id = None
        if document:
            body = f"{body}\n{_file_caption(document)}".strip()
            kind = "file"
            file_id = document.file_id
        elif photo:
            body = f"{body}\n{_photo_caption(photo, user_caption=None)}".strip()
            kind = "photo"
            file_id = photo.file_id

    entry: dict = {
        "type": "message",
        "msg_id": new_conversation_msg_id(),
        "from_role": role,
        "from_telegram_id": user_id,
        "text": body[:4000],
        "application_id": application_id,
        "work_type": app.work_type_name,
        "topic": app.topic,
        "at": utc_now_iso(),
        "content_kind": kind,
    }
    if file_id:
        entry["file_id"] = file_id
    if document and getattr(document, "file_name", None):
        entry["attachment_name"] = (document.file_name or "файл").strip()[:200]
    if telegram_message_id is not None:
        entry["customer_telegram_message_id"] = int(telegram_message_id)
    store.manager_inbox.append(entry)
    store.upsert_customer_message_task(application_id, body[:500])
    store.save()
    from bot.panel_feed import touch_manager_panel_feed

    touch_manager_panel_feed()

    app_line = f"\nЗаявка {application_id[:8]}: {app.work_type_name} — {app.topic[:50]}"
    forum_delivered = False
    if forum_enabled():
        if file_id:
            forum_delivered = await ensure_application_forum_topic(bot, app)
        else:
            forum_delivered = await route_client_message_to_forum(
                bot, app, user_id, body[:500]
            )

    if file_id:
        await _forward_attachment(
            bot,
            app=app,
            application_id=application_id,
            app_line=app_line,
            body=body,
            file_id=file_id,
            content_kind=kind,
        )
    elif mirror_customer_text_to_manager_dm() or not forum_delivered:
        claimed = store.application_claimed_by(application_id)
        mids = (
            [claimed]
            if claimed
            else [m for m in settings.manager_ids() if m != user_id]
        )
        for mid in mids:
            if mid == user_id:
                continue
            try:
                await pace_telegram_api()
                await bot.send_message(
                    mid,
                    f"💬 <b>Клиент</b>{app_line}\n{escape_html(body[:500])}",
                    reply_markup=manager_open_kb(application_id),
                )
            except Exception:
                pass

    consume_customer_send_quota(user_id, 1)

    n = len(body)
    if kind == "photo":
        file_word = "Фото передано менеджеру."
    elif file_id:
        file_word = "Файл передан менеджеру."
    else:
        file_word = f"Символов: {n}."
    ack = f"✓ Отправлено · <code>{application_id[:8]}</code>\n{file_word}"
    if n > CLIENT_MESSAGE_SOFT_LIMIT and not file_id:
        ack += f"\nДлинные тексты удобнее присылать файлом."
    return True, ack


def customer_disallowed_media_reason(message: Message) -> str | None:
    """Голосовые и кружки в диалог с менеджером не передаём."""
    if message.voice:
        return (
            "🎤 <b>Голосовые не принимаются</b> — напишите текстом "
            "или пришлите <b>документ</b> (📎) / фото."
        )
    if message.video_note:
        return (
            "⭕ <b>Кружки не принимаются</b> — напишите текстом "
            "или приложите фото / видео <b>файлом</b> (📎)."
        )
    return None


def telegram_message_payload(
    message: Message,
) -> tuple[str | None, Document | None, PhotoSize | None]:
    """Текст/подпись, документ, лучшее фото (если есть)."""
    text = (message.text or message.caption or "").strip() or None
    doc = message.document
    photo = message.photo[-1] if message.photo else None
    return text, doc, photo


def batch_ack(
    application_id: str,
    *,
    sent: int,
    skipped: int,
    last_ack: str,
    album_trim: str = "",
) -> str:
    if sent <= 0:
        return (
            "Не принято: отправьте <b>документ</b> (📎 Файл) "
            "или фото. Альбомы обрабатываются пачкой.\n"
            "<i>Голосовые и кружки не поддерживаются.</i>"
        )
    if sent == 1:
        out = last_ack
        if album_trim:
            out += album_trim
        return out
    base = (
        f"✓ Отправлено · <code>{application_id[:8]}</code>\n"
        f"Вложений передано: <b>{sent}</b>."
    )
    if skipped:
        base += f"\nПропущено: {skipped}."
    if album_trim:
        base += album_trim
    return base
