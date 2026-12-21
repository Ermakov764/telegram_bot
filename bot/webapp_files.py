"""Файлы заявки для Mini App (прокси Telegram file_id)."""

from __future__ import annotations

from urllib.parse import quote

import mimetypes
import re
from io import BytesIO
from pathlib import PurePosixPath
from typing import Any

from aiogram import Bot

from bot.storage import ApplicationDraft, store

_FILE_SIZE_TAIL_RE = re.compile(
    r"\s*[·•\-–—]\s*[\d.,]+\s*(?:KB|КБ|MB|МБ|GB|ГБ|B|байт)?\s*$",
    re.IGNORECASE,
)


def clean_attachment_display_name(raw: str) -> str:
    """Убрать «· 8 КБ» и обёртку 📎 — иначе нет расширения и нет «Просмотра»."""
    s = (raw or "").strip()
    if not s:
        return "файл"
    if "📎" in s:
        for line in s.replace("\r", "\n").split("\n"):
            line = line.strip()
            if "📎" in line:
                s = line.split("📎", 1)[-1].strip()
                break
        else:
            s = s.split("📎", 1)[-1].strip()
    s = _FILE_SIZE_TAIL_RE.sub("", s).strip().strip("\"'")
    return (s[:200] or "файл")


def message_attachment_name(m: dict[str, Any], app: ApplicationDraft | None) -> str:
    explicit = (m.get("attachment_name") or "").strip()
    if explicit:
        return clean_attachment_display_name(explicit)
    if m.get("label") == "payment_receipt" and app and app.payment_receipt:
        return clean_attachment_display_name(
            str(app.payment_receipt.get("name") or "чек")
        )
    text = (m.get("text") or "").strip()
    if text.startswith("📎"):
        return clean_attachment_display_name(text[1:].strip())
    if text.startswith("Прикреплен файл"):
        rest = text.removeprefix("Прикреплен файл").strip()
        if rest.startswith("📎"):
            rest = rest[1:].strip()
        if rest:
            return clean_attachment_display_name(rest)
    if text.lower().startswith("чек оплаты:"):
        return clean_attachment_display_name(text.split(":", 1)[-1].strip() or "чек")
    kind = m.get("content_kind", "file")
    return "скриншот" if kind == "photo" else "файл"


def _file_row(
    *,
    file_id: str,
    kind: str,
    name: str,
    at: str,
    source: str,
    label: str = "",
) -> dict[str, Any]:
    return {
        "file_id": file_id,
        "kind": kind if kind in ("photo", "file", "video") else "file",
        "name": name[:200] or "файл",
        "at": at or "",
        "source": source,
        "label": label,
    }


def application_files(application_id: str) -> list[dict[str, Any]]:
    """Все file_id по заявке: ТЗ, чек, переписка."""
    app = store.applications.get(application_id)
    if not app:
        return []
    seen: set[str] = set()
    out: list[dict[str, Any]] = []

    def add(row: dict[str, Any]) -> None:
        fid = row.get("file_id")
        if not fid or fid in seen:
            return
        seen.add(fid)
        out.append(row)

    for att in app.draft_attachments or []:
        fid = att.get("file_id")
        if not fid:
            continue
        add(
            _file_row(
                file_id=fid,
                kind=att.get("kind", "file"),
                name=str(att.get("name") or "вложение"),
                at=str(att.get("at") or app.created_at or ""),
                source="draft",
                label="tz",
            )
        )

    if isinstance(app.payment_receipt, dict):
        from bot.payment_receipt_util import receipt_file_entries

        for pr in receipt_file_entries(app.payment_receipt):
            add(
                _file_row(
                    file_id=pr["file_id"],
                    kind=pr.get("kind", "file"),
                    name=str(pr.get("name") or "чек оплаты"),
                    at=str(pr.get("at") or ""),
                    source="receipt",
                    label="payment_receipt",
                )
            )

    for m in store.manager_inbox:
        if m.get("application_id") != application_id:
            continue
        fid = m.get("file_id")
        if not fid:
            continue
        add(
            _file_row(
                file_id=fid,
                kind=m.get("content_kind", "file"),
                name=message_attachment_name(m, app),
                at=str(m.get("at") or ""),
                source="message",
                label=str(m.get("label") or ""),
            )
        )

    out.sort(key=lambda x: x.get("at") or "")
    return out


def file_belongs_to_application(application_id: str, file_id: str) -> bool:
    return any(f["file_id"] == file_id for f in application_files(application_id))


def attachment_display_filename(
    application_id: str,
    file_id: str,
    tg_filename: str = "",
    mime: str = "",
) -> str:
    """Имя для скачивания: из чата/заявки, не documents/file_1 из Telegram."""
    hint = ""
    for f in application_files(application_id):
        if f["file_id"] == file_id:
            hint = str(f.get("name") or "").strip()
            break
    name = hint or tg_filename or "file"
    base = PurePosixPath(name).name
    if "." not in base:
        ext = mimetypes.guess_extension(mime or "") or ""
        if ext == ".jpe":
            ext = ".jpg"
        if not ext and (mime or "").lower() == "application/pdf":
            ext = ".pdf"
        if ext:
            name = f"{name}{ext}"
    safe = name.replace("\r", "").replace("\n", "").replace('"', "'").strip()
    return (safe[:200] or "file.bin")


async def download_telegram_file(
    bot: Bot, file_id: str, *, use_archive: bool = True
) -> tuple[bytes, str, str]:
    if use_archive:
        import asyncio
        from bot.telegram_file_archive import archived_reference
        from bot.file_service_client import fetch_original

        archived = await asyncio.to_thread(archived_reference, file_id)
        if archived:
            version, scope, name = archived
            data, mime = await asyncio.to_thread(fetch_original, version, scope)
            return data, mime, name or "file"
    tg_file = await bot.get_file(file_id)
    if not tg_file or not tg_file.file_path:
        raise ValueError("FILE_NOT_FOUND")
    bio = BytesIO()
    await bot.download(tg_file, bio)
    data = bio.getvalue()
    path = PurePosixPath(tg_file.file_path)
    filename = path.name or "file.bin"
    mime, _ = mimetypes.guess_type(filename)
    if not mime:
        if filename.lower().endswith((".jpg", ".jpeg")):
            mime = "image/jpeg"
        elif (tg_file.file_path or "").startswith("photos/"):
            mime = "image/jpeg"
        else:
            mime = "application/octet-stream"
    return data, mime, filename

async def read_telegram_file(file_id: str) -> tuple[bytes, str, str]:
    """Load a file with a managed Telegram client session."""
    from bot.bot_client import with_bot

    async def load(bot):
        return await download_telegram_file(bot, file_id)

    return await with_bot(load)


def content_disposition_filename(filename: str, *, inline: bool) -> str:
    safe = filename.replace('"', "'").replace("\r", "").replace("\n", "").strip()
    disp = "inline" if inline else "attachment"
    ascii_name = safe.encode("ascii", "ignore").decode() or "download"
    if ascii_name != safe:
        return f"{disp}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(safe)}"
    return f'{disp}; filename="{safe}"'
