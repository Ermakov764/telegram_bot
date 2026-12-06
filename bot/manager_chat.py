"""Режим «в чате по заявке» для менеджера."""

from __future__ import annotations

from aiogram.types import (
    BufferedInputFile,
    InputMediaDocument,
    InputMediaPhoto,
    InputMediaVideo,
    Message,
    ReplyParameters,
)

from bot.formatting import escape_html, short_time
from bot.storage import store

_HISTORY_CHUNK = 3600


def _history_lines(application_id: str) -> list[str]:
    rows = store.conversation_for_application(application_id, limit=None)
    lines: list[str] = []
    for r in rows:
        ts = short_time(r.get("at", "")) or "—"
        if r.get("who") == "client":
            who = "👤 Клиент"
        else:
            mid = r.get("manager_telegram_id")
            who = f"👔 Менеджер tg:{mid}" if mid else "👔 Менеджер"
        text = escape_html((r.get("text") or "").strip())
        lines.append(f"[{ts}] {who}\n{text}")
    return lines


def history_chunks(application_id: str) -> list[str]:
    lines = _history_lines(application_id)
    tag = application_id[:8]
    if not lines:
        return [f"<i>История по заявке <code>{tag}</code> пуста.</i>"]
    header = (
        f"📜 <b>История</b> · <code>{tag}</code> · {len(lines)} сообщ.\n"
        f"<i>Общий журнал для всех менеджеров по этой заявке.</i>\n\n"
    )
    chunks: list[str] = []
    buf = header
    for block in lines:
        piece = block + "\n\n"
        if len(buf) + len(piece) > _HISTORY_CHUNK and buf.strip():
            chunks.append(buf.rstrip())
            buf = ""
        buf += piece
    if buf.strip():
        chunks.append(buf.rstrip())
    for i, ch in enumerate(chunks):
        if len(chunks) > 1:
            chunks[i] = f"<b>Часть {i + 1}/{len(chunks)}</b>\n\n" + ch
    return chunks


async def send_full_history(anchor: Message, application_id: str) -> None:
    for chunk in history_chunks(application_id):
        await anchor.answer(chunk)


def _reply_parameters(application_id: str, reply_to_msg_id: str | None) -> ReplyParameters | None:
    mid = store.customer_telegram_reply_target(application_id, reply_to_msg_id)
    if not mid:
        return None
    return ReplyParameters(message_id=mid)


async def _send_text_to_customer_chat(
    bot,
    *,
    customer_id: int,
    application_id: str,
    text: str,
    reply_to_msg_id: str | None,
    out_msg_id: str,
) -> None:
    body = f"👔 <b>Менеджер</b>\n{escape_html(text)}"
    rp = _reply_parameters(application_id, reply_to_msg_id)
    try:
        sent = await bot.send_message(
            customer_id,
            body,
            reply_parameters=rp,
        )
        store.set_inbox_customer_telegram_message_id(out_msg_id, sent.message_id)
    except Exception:
        if rp:
            try:
                sent = await bot.send_message(customer_id, body)
                store.set_inbox_customer_telegram_message_id(out_msg_id, sent.message_id)
            except Exception:
                pass


async def deliver_to_customer(
    bot,
    *,
    application_id: str,
    customer_id: int,
    manager_id: int,
    text: str,
    mirror_forum: bool = True,
    reply_to_msg_id: str | None = None,
) -> tuple[bool, bool]:
    from bot.forum_topics import post_manager_mirror

    out_msg_id = store.log_manager_out(
        application_id,
        text,
        customer_telegram_id=customer_id,
        manager_telegram_id=manager_id,
        kind="text",
        reply_to_msg_id=reply_to_msg_id,
    )
    await _send_text_to_customer_chat(
        bot,
        customer_id=customer_id,
        application_id=application_id,
        text=text,
        reply_to_msg_id=reply_to_msg_id,
        out_msg_id=out_msg_id,
    )
    store.push_customer_message(customer_id, text, kind="manager", application_id=application_id)
    store.complete_tasks(application_id, task_types={"customer_message"})
    app = store.applications.get(application_id)
    if mirror_forum and app:
        await post_manager_mirror(bot, app, manager_id, text)
    if not app:
        return False, False
    from bot.customer_notify import notify_customer_manager_reply

    pushed = await notify_customer_manager_reply(
        bot, app, kind="message", manager_id=manager_id
    )
    return True, pushed


_IMAGE_EXT = frozenset(
    {"png", "jpg", "jpeg", "webp", "gif", "bmp", "heic", "heif", "avif", "tiff", "tif"}
)


def resolve_content_mime(raw: bytes, mime: str | None, filename: str) -> str:
    m = (mime or "").split(";", 1)[0].strip().lower()
    if m and m not in ("application/octet-stream", "binary/octet-stream"):
        return m
    name = (filename or "").lower()
    if name.endswith(".png") or raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if name.endswith((".jpg", ".jpeg")) or raw[:2] == b"\xff\xd8":
        return "image/jpeg"
    if name.endswith(".webp") or raw[:4] == b"RIFF" and len(raw) > 12 and raw[8:12] == b"WEBP":
        return "image/webp"
    if name.endswith(".gif") or raw[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if name.endswith(".pdf") or raw[:5] == b"%PDF-":
        return "application/pdf"
    if name.endswith((".zip", ".jar")) or (len(raw) > 3 and raw[:2] == b"PK"):
        return "application/zip"
    if name.endswith(".rar"):
        return "application/vnd.rar"
    if name.endswith(".7z"):
        return "application/x-7z-compressed"
    if name.endswith((".mp4", ".m4v")):
        return "video/mp4"
    if name.endswith(".webm"):
        return "video/webm"
    if name.endswith((".mov", ".qt")):
        return "video/quicktime"
    if name.endswith((".mkv", ".avi", ".mpeg", ".mpg")):
        return "video/x-msvideo" if name.endswith(".avi") else "video/mp4"
    ext = name.rsplit(".", 1)[-1] if "." in name else ""
    if ext in _IMAGE_EXT:
        return f"image/{'jpeg' if ext in ('jpg', 'jpeg') else ext}"
    return m or "application/octet-stream"


def _mime_is_photo(mime: str, filename: str = "", raw: bytes = b"") -> bool:
    return resolve_content_mime(raw, mime, filename).startswith("image/")


def _mime_is_video(mime: str, filename: str = "", raw: bytes = b"") -> bool:
    return resolve_content_mime(raw, mime, filename).startswith("video/")


async def deliver_attachment_to_customer(
    bot,
    *,
    application_id: str,
    customer_id: int,
    manager_id: int,
    file_bytes: bytes,
    filename: str,
    mime: str,
    caption: str = "",
    mirror_forum: bool = True,
    push_inbox: bool = True,
    notify_customer: bool = True,
    reply_to_msg_id: str | None = None,
) -> tuple[bool, bool]:
    from bot.forum_topics import post_manager_mirror, topic_is_open
    from bot.customer_notify import notify_customer_manager_reply

    from bot.storage import store
    order = store.active_order_for_application(application_id)
    if order and any(d.get("status") == "open" for d in order.disputes):
        return False, False
    safe_name = (filename or "file").strip()[:200] or "file"
    cap = (caption or "").strip()[:1024]
    resolved = resolve_content_mime(file_bytes, mime, safe_name)
    is_photo = resolved.startswith("image/")
    is_video = resolved.startswith("video/")
    kind = "photo" if is_photo else ("video" if is_video else "file")
    log_text = cap or f"📎 {safe_name}"

    bio = BufferedInputFile(file_bytes, filename=safe_name)
    rp = _reply_parameters(application_id, reply_to_msg_id)
    try:
        if is_photo:
            sent = await bot.send_photo(
                customer_id, bio, caption=cap or None, reply_parameters=rp
            )
            file_id = sent.photo[-1].file_id if sent.photo else None
        elif is_video:
            sent = await bot.send_video(
                customer_id, bio, caption=cap or None, reply_parameters=rp
            )
            file_id = sent.video.file_id if sent.video else None
        else:
            sent = await bot.send_document(
                customer_id, bio, caption=cap or None, reply_parameters=rp
            )
            file_id = sent.document.file_id if sent.document else None
    except Exception:
        if rp:
            try:
                if is_photo:
                    sent = await bot.send_photo(customer_id, bio, caption=cap or None)
                elif is_video:
                    sent = await bot.send_video(customer_id, bio, caption=cap or None)
                else:
                    sent = await bot.send_document(customer_id, bio, caption=cap or None)
                file_id = None
                if sent.photo:
                    file_id = sent.photo[-1].file_id
                elif sent.video:
                    file_id = sent.video.file_id
                elif sent.document:
                    file_id = sent.document.file_id
            except Exception:
                return False, False
        else:
            return False, False

    if not file_id:
        return False, False

    out_msg_id = store.log_manager_out(
        application_id,
        log_text,
        customer_telegram_id=customer_id,
        manager_telegram_id=manager_id,
        kind=kind,
        file_id=file_id,
        attachment_name=safe_name if kind == "file" else None,
        reply_to_msg_id=reply_to_msg_id,
    )
    store.set_inbox_customer_telegram_message_id(out_msg_id, sent.message_id)
    if push_inbox:
        store.push_customer_message(
            customer_id, log_text, kind="manager", application_id=application_id
        )
    store.complete_tasks(application_id, task_types={"customer_message"})
    app = store.applications.get(application_id)
    if mirror_forum and app and topic_is_open(app):
        if app.forum_chat_id and app.forum_thread_id:
            try:
                if is_photo:
                    await bot.send_photo(
                        app.forum_chat_id,
                        file_id,
                        message_thread_id=app.forum_thread_id,
                        caption=escape_html(log_text[:900]),
                    )
                elif is_video:
                    await bot.send_video(
                        app.forum_chat_id,
                        file_id,
                        message_thread_id=app.forum_thread_id,
                        caption=escape_html(log_text[:900]),
                    )
                else:
                    await bot.send_document(
                        app.forum_chat_id,
                        file_id,
                        message_thread_id=app.forum_thread_id,
                        caption=escape_html(log_text[:900]),
                    )
            except Exception:
                await post_manager_mirror(bot, app, manager_id, log_text)
        else:
            await post_manager_mirror(bot, app, manager_id, log_text)
    elif mirror_forum and app:
        await post_manager_mirror(bot, app, manager_id, log_text)

    if not app:
        return True, False
    if not notify_customer:
        return True, False
    pushed = await notify_customer_manager_reply(
        bot, app, kind="message", manager_id=manager_id
    )
    return True, pushed


async def _mirror_media_group_to_forum(
    bot,
    app,
    manager_id: int,
    sent_msgs: list[Message],
    *,
    caption_html: str | None,
) -> None:
    from bot.forum_topics import post_manager_mirror, topic_is_open

    if not topic_is_open(app) or not app.forum_chat_id or not app.forum_thread_id:
        if caption_html:
            await post_manager_mirror(bot, app, manager_id, caption_html)
        return
    media: list[InputMediaPhoto | InputMediaDocument | InputMediaVideo] = []
    for msg in sent_msgs:
        if msg.photo:
            media.append(InputMediaPhoto(media=msg.photo[-1].file_id))
        elif msg.video:
            media.append(InputMediaVideo(media=msg.video.file_id))
        elif msg.document:
            media.append(InputMediaDocument(media=msg.document.file_id))
    if not media:
        return
    if caption_html:
        media[0].caption = caption_html
    try:
        await bot.send_media_group(
            app.forum_chat_id,
            media=media,
            message_thread_id=app.forum_thread_id,
        )
    except Exception:
        await post_manager_mirror(bot, app, manager_id, caption_html or "📎 Файлы")


def _file_id_from_message(msg: Message) -> tuple[str | None, str, str]:
    """(file_id, kind, display_name)."""
    if msg.photo:
        return msg.photo[-1].file_id, "photo", "photo"
    if msg.document:
        name = (msg.document.file_name or "file").strip()[:200] or "file"
        return msg.document.file_id, "file", name
    if msg.video:
        name = (msg.video.file_name or "video").strip()[:200] or "video"
        return msg.video.file_id, "file", name
    return None, "file", "file"


async def deliver_attachments_batch(
    bot,
    *,
    application_id: str,
    customer_id: int,
    manager_id: int,
    items: list[tuple[bytes, str, str]],
    caption: str = "",
    group: bool = True,
    mirror_forum: bool = True,
    reply_to_msg_id: str | None = None,
) -> tuple[bool, bool]:
    from bot.forum_topics import topic_is_open
    from bot.customer_notify import notify_customer_manager_reply

    from bot.storage import store
    order = store.active_order_for_application(application_id)
    if order and any(d.get("status") == "open" for d in order.disputes):
        return False, False
    if not items:
        return False, False
    cap = (caption or "").strip()[:1024]
    if len(items) == 1:
        raw, name, mime = items[0]
        return await deliver_attachment_to_customer(
            bot,
            application_id=application_id,
            customer_id=customer_id,
            manager_id=manager_id,
            file_bytes=raw,
            filename=name,
            mime=mime,
            caption=cap,
            mirror_forum=mirror_forum,
            reply_to_msg_id=reply_to_msg_id,
        )

    async def send_sequential() -> tuple[bool, bool]:
        ok_all = True
        last = len(items) - 1
        for i, (raw, name, mime) in enumerate(items):
            ok, _ = await deliver_attachment_to_customer(
                bot,
                application_id=application_id,
                customer_id=customer_id,
                manager_id=manager_id,
                file_bytes=raw,
                filename=name,
                mime=mime,
                caption=cap if i == 0 else "",
                mirror_forum=False,
                push_inbox=False,
                notify_customer=i == last,
                reply_to_msg_id=reply_to_msg_id if i == 0 else None,
            )
            ok_all = ok_all and ok
        if not ok_all:
            return False, False
        inbox_line = cap or f"📎 {len(items)} вложений"
        store.push_customer_message(
            customer_id, inbox_line, kind="manager", application_id=application_id
        )
        return True, True

    if not group:
        return await send_sequential()

    media: list[InputMediaPhoto | InputMediaDocument | InputMediaVideo] = []
    all_photos = True
    for i, (raw, name, mime) in enumerate(items[:10]):
        safe_name = (name or "file").strip()[:200] or "file"
        bio = BufferedInputFile(raw, filename=safe_name)
        item_cap = cap if i == 0 else None
        is_photo = _mime_is_photo(mime, safe_name, raw)
        is_video = _mime_is_video(mime, safe_name, raw)
        all_photos = all_photos and is_photo
        if is_photo:
            media.append(InputMediaPhoto(media=bio, caption=item_cap))
        elif is_video:
            media.append(InputMediaVideo(media=bio, caption=item_cap))
        else:
            media.append(InputMediaDocument(media=bio, caption=item_cap))

    sent_msgs: list[Message] | None = None
    rp = _reply_parameters(application_id, reply_to_msg_id)
    try:
        if rp and media:
            try:
                first = media[0]
                if isinstance(first, InputMediaPhoto):
                    sent = await bot.send_photo(
                        customer_id,
                        first.media,
                        caption=first.caption,
                        reply_parameters=rp,
                    )
                elif isinstance(first, InputMediaVideo):
                    sent = await bot.send_video(
                        customer_id,
                        first.media,
                        caption=first.caption,
                        reply_parameters=rp,
                    )
                else:
                    sent = await bot.send_document(
                        customer_id,
                        first.media,
                        caption=first.caption,
                        reply_parameters=rp,
                    )
                rest = media[1:]
                sent_msgs = [sent]
                if rest:
                    sent_msgs.extend(
                        list(await bot.send_media_group(customer_id, media=rest))
                    )
            except Exception:
                sent_msgs = list(await bot.send_media_group(customer_id, media=media))
        else:
            sent_msgs = list(await bot.send_media_group(customer_id, media=media))
    except Exception:
        return await send_sequential()

    if not sent_msgs:
        return False, False

    for i, msg in enumerate(sent_msgs):
        file_id, kind, disp = _file_id_from_message(msg)
        if not file_id:
            continue
        log_text = cap if i == 0 and cap else f"📎 {disp}"
        out_msg_id = store.log_manager_out(
            application_id,
            log_text,
            customer_telegram_id=customer_id,
            manager_telegram_id=manager_id,
            kind=kind,
            file_id=file_id,
            reply_to_msg_id=reply_to_msg_id if i == 0 else None,
        )
        store.set_inbox_customer_telegram_message_id(out_msg_id, msg.message_id)

    n = len(sent_msgs)
    inbox_line = cap or (f"📎 {n} фото" if all_photos else f"📎 {n} вложений")
    store.push_customer_message(
        customer_id, inbox_line, kind="manager", application_id=application_id
    )
    store.complete_tasks(application_id, task_types={"customer_message"})
    app = store.applications.get(application_id)

    if mirror_forum and app and topic_is_open(app):
        cap_html = escape_html(cap[:900]) if cap else None
        await _mirror_media_group_to_forum(
            bot, app, manager_id, sent_msgs, caption_html=cap_html
        )

    if not app:
        return True, False
    pushed = await notify_customer_manager_reply(
        bot, app, kind="message", manager_id=manager_id
    )
    return True, pushed