"""Исходящие сообщения заказчика менеджеру (текст и файлы)."""

from __future__ import annotations

from aiogram import Bot
from aiogram.types import Document, Message, PhotoSize

from bot.config import settings
from bot.customer_limits import attachment_too_large, consume_customer_send_quota
from bot.customer_dialogue import CLIENT_MESSAGE_SOFT_LIMIT
from bot.formatting import escape_html
from bot.manager_delivery import flush_manager_events, queue_manager_event
from bot.storage import new_conversation_msg_id, store, utc_now_iso


def _file_caption(doc: Document) -> str:
    name = doc.file_name or "файл"
    size = doc.file_size or 0
    kb = f" · {size // 1024} КБ" if size else ""
    return f"{name}{kb}"


def _photo_caption(photo: PhotoSize, *, user_caption: str | None) -> str:
    if user_caption and user_caption.strip():
        return user_caption.strip()[:4000]
    size = photo.file_size or 0
    kb = f" · {size // 1024} КБ" if size else ""
    return f"фото{kb}"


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

    body, kind, file_id = _customer_message_content(text, document, photo)
    if not body and not document and not photo:
        return False, "Пустое сообщение"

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
    queue_manager_event(
        app,
        key=f"customer:{application_id}:{entry['msg_id']}",
        text=f"💬 <b>Клиент</b>{app_line}\n{escape_html(body[:500])}",
        file_id=file_id,
        content_kind=kind,
        file_name=entry.get("attachment_name"),
    )
    await flush_manager_events(bot, application_id=application_id)

    consume_customer_send_quota(user_id, 1)

    return _customer_delivery_ack(application_id, body, kind, file_id)


def customer_disallowed_media_reason(message: Message) -> str | None:
    """Голосовые и кружки в диалог с менеджером не передаём."""
    if message.voice:
        return (
            "🎤 <b>Голосовые не принимаются</b> — напишите текстом "
            "или пришлите <b>документ</b> / фото."
        )
    if message.video_note:
        return (
            "⭕ <b>Кружки не принимаются</b> — напишите текстом "
            "или приложите фото / видео <b>файлом</b>."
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
            "Не принято: отправьте <b>документ</b> (Файл) "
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


def _customer_message_content(text, document, photo):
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
            return "", "text", None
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

    return body, kind, file_id


def _customer_delivery_ack(application_id, body, kind, file_id):
    n = len(body)
    if kind == "photo":
        file_word = "Фото передано менеджеру."
    elif file_id:
        file_word = "Файл передан менеджеру."
    else:
        file_word = f"Символов: {n}."
    ack = f"✓ Отправлено · <code>{application_id[:8]}</code>\n{file_word}"
    if n > CLIENT_MESSAGE_SOFT_LIMIT and not file_id:
        ack += "\nДлинные тексты удобнее присылать файлом."
    return True, ack
