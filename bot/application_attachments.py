"""Вложения к заявке на этапе оформления (черновик)."""

from __future__ import annotations

from aiogram import Bot
from aiogram.types import Document, Message, PhotoSize

from bot.config import settings
from bot.customer_limits import attachment_too_large
from bot.customer_messaging import telegram_message_payload
from bot.formatting import escape_html
from bot.keyboards import manager_open_kb
from bot.storage import ApplicationDraft, store, utc_now_iso
from bot.telegram_pace import pace_telegram_api

def draft_attachments_limit() -> int:
    return max(1, settings.application_max_draft_attachments)


EXTRA_FILES_ROUTE = (
    "Дополнительные документы вы можете направить менеджеру: "
    "«Мои заявки» → заявка → <b>💬 Диалог с менеджером</b>."
)


def draft_limit_overflow_note(
    *, rejected: int = 0, accepted_in_batch: int = 0
) -> str:
    limit = draft_attachments_limit()
    lines = [f"⚠️ Лимит оформления: <b>{limit}</b> файлов."]
    if accepted_in_batch or rejected:
        bits: list[str] = []
        if accepted_in_batch:
            bits.append(f"принято <b>{accepted_in_batch}</b>")
        if rejected:
            bits.append(f"не принято <b>{rejected}</b>")
        lines.append(f"Из последней отправки: {', '.join(bits)}.")
    lines.append(f"<i>{EXTRA_FILES_ROUTE}</i>")
    return "\n".join(lines)


def attachments_step_text(app: ApplicationDraft, *, footnote: str = "") -> str:
    limit = draft_attachments_limit()
    n = len(app.draft_attachments)
    from bot.application_details import required_attachments
    requirement = f"обязательно: минимум {required_attachments(app)}" if app.detailed_form else "необязательно"
    lines = [
        f"📎 <b>Материалы к заявке</b> ({requirement})",
        "Методичка, задание, ТЗ — <b>документом</b> (📎 Файл).",
        f"До <b>{limit}</b> файлов в шаге. При отправке заявки все уходят менеджеру.",
        "",
        f"Уже прикреплено: <b>{n}</b>.",
    ]
    if n:
        for i, att in enumerate(app.draft_attachments, start=1):
            lines.append(f"{i}. {escape_html(att.get('name', 'файл'))}")
    if n >= limit and not footnote:
        lines.extend(["", f"<i>{EXTRA_FILES_ROUTE}</i>"])
    lines.extend(
        [
            "",
            "«Готово» — к проверке заявки." if app.detailed_form else "«Готово» — к проверке заявки · «Пропустить» — без файлов.",
        ]
    )
    if footnote:
        lines.extend(["", footnote])
    return "\n".join(lines)


def attachments_kb(app: ApplicationDraft | None = None) -> "InlineKeyboardMarkup":
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✓ Готово", callback_data="app:att:done"),
                *([] if app and app.detailed_form else [InlineKeyboardButton(text="Пропустить", callback_data="app:att:skip")]),
            ],
            [InlineKeyboardButton(text="Отмена", callback_data="app:cancel")],
        ]
    )


def try_add_draft_attachment(
    app_id: str,
    *,
    document: Document | None,
    photo: PhotoSize | None,
) -> tuple[bool, str]:
    app = store.applications.get(app_id)
    if not app or app.status != "draft":
        return False, "Черновик не найден."
    limit = draft_attachments_limit()
    if len(app.draft_attachments) >= limit:
        return False, draft_limit_overflow_note()
    if document:
        if attachment_too_large(document.file_size):
            return False, f"Файл больше {settings.customer_max_file_mb} МБ."
        app.draft_attachments.append(
            {
                "file_id": document.file_id,
                "kind": "file",
                "name": document.file_name or "документ",
                "size": document.file_size or 0,
                "at": utc_now_iso(),
            }
        )
    elif photo:
        if attachment_too_large(photo.file_size):
            return False, f"Фото больше {settings.customer_max_file_mb} МБ."
        app.draft_attachments.append(
            {
                "file_id": photo.file_id,
                "kind": "photo",
                "name": "фото",
                "size": photo.file_size or 0,
                "at": utc_now_iso(),
            }
        )
    else:
        return False, "Отправьте <b>документ</b> (📎) или фото."
    store.save()
    n = len(app.draft_attachments)
    return True, f"✓ Прикреплено ({n}/{limit}). Можно ещё или «Готово»."


def draft_attachments_summary(app: ApplicationDraft) -> str:
    """Короткая строка для уведомлений (не экран подтверждения)."""
    n = len(app.draft_attachments)
    if not n:
        return "Материалы: без вложений"
    names = ", ".join(a.get("name", "файл")[:30] for a in app.draft_attachments[:3])
    return f"Материалы: <b>{n}</b> ({escape_html(names)})"


def draft_attachments_confirm_block(
    app: ApplicationDraft, *, overflow_note: str = ""
) -> str:
    n = len(app.draft_attachments)
    limit = draft_attachments_limit()
    if not n:
        return "• <b>Материалы:</b> без вложений"
    lines = [f"• <b>Материалы</b> · прикреплено <b>{n}</b>:"]
    for i, att in enumerate(app.draft_attachments, start=1):
        lines.append(f"  {i}. {escape_html(att.get('name', 'файл'))}")
    if overflow_note:
        lines.extend(["", overflow_note])
    elif n >= limit:
        lines.extend(["", f"<i>{EXTRA_FILES_ROUTE}</i>"])
    return "\n".join(lines)


async def commit_and_forward_draft_files(bot: Bot, app: ApplicationDraft) -> None:
    """После submit — в переписку и менеджерам."""
    if not app.draft_attachments:
        return
    app_line = f"\nЗаявка {app.id[:8]}: {app.work_type_name} — {app.topic[:50]}"
    for att in app.draft_attachments:
        body = f"Прикреплен файл 📎 {att.get('name', 'файл')}"
        store.manager_inbox.append(
            {
                "type": "message",
                "from_role": "customer",
                "from_telegram_id": app.customer_telegram_id,
                "text": body[:4000],
                "application_id": app.id,
                "work_type": app.work_type_name,
                "topic": app.topic,
                "at": att.get("at") or utc_now_iso(),
                "content_kind": att.get("kind", "file"),
                "file_id": att.get("file_id"),
                "label": "tz",
            }
        )
    store.save()
    from bot.forum_topics import (
        ensure_application_forum_topic,
        forum_enabled,
        topic_is_open,
    )
    from bot.manager_delivery import mirror_customer_files_to_manager_dm

    if forum_enabled() and not topic_is_open(app):
        await ensure_application_forum_topic(bot, app)

    for att in app.draft_attachments:
        fid = att.get("file_id")
        if not fid:
            continue
        name = att.get("name", "файл")
        cap = f"📎 <b>К заявке</b>{app_line}\n{escape_html(name)}"
        kind = att.get("kind", "file")
        sent_to_forum = False
        if forum_enabled() and topic_is_open(app):
            try:
                await pace_telegram_api()
                if kind == "photo":
                    await bot.send_photo(
                        app.forum_chat_id,
                        fid,
                        message_thread_id=app.forum_thread_id,
                        caption=cap[:900],
                    )
                else:
                    await bot.send_document(
                        app.forum_chat_id,
                        fid,
                        message_thread_id=app.forum_thread_id,
                        caption=cap[:900],
                    )
                sent_to_forum = True
            except Exception:
                pass
        should_fallback_to_dm = forum_enabled() and not sent_to_forum
        if mirror_customer_files_to_manager_dm() or should_fallback_to_dm:
            for mid in settings.manager_ids():
                if mid == app.customer_telegram_id:
                    continue
                try:
                    await pace_telegram_api()
                    if kind == "photo":
                        await bot.send_photo(
                            mid,
                            fid,
                            caption=cap,
                            reply_markup=manager_open_kb(app.id),
                        )
                    else:
                        await bot.send_document(
                            mid,
                            fid,
                            caption=cap,
                            reply_markup=manager_open_kb(app.id),
                        )
                except Exception:
                    pass

