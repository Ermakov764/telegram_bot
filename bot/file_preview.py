"""In-process file preview service (TZ §12.2) — safe text/HTML listings, no macro execution."""

from __future__ import annotations

import csv
import base64
import json
import os
import shutil
import subprocess
import tempfile
from html import escape
from io import BytesIO, StringIO
from pathlib import Path, PurePath
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException

from bot.xlsx_preview import xlsx_preview_html

MAX_TEXT_CHARS = 200_000
MAX_PDF_PAGES = 80
MAX_PDF_EMBED_BYTES = 25 * 1024 * 1024
MAX_ZIP_ENTRIES = 500
MAX_ZIP_UNCOMPRESSED = 50 * 1024 * 1024
MAX_ARCHIVE_FILES = 5000
MAX_CSV_ROWS = 200
MAX_CSV_COLS = 40
MAX_PPTX_SLIDES = 40
MAX_XLS_ROWS = 200
MAX_XLS_COLS = 40
MAX_MEDIA_PREVIEW_BYTES = 80 * 1024 * 1024


class PreviewUnsupported(Exception):
    """Format cannot be rendered inline; client should offer download."""


def _libreoffice_bin() -> str | None:
    custom = (os.environ.get("LIBREOFFICE_BIN") or "").strip()
    if custom and Path(custom).exists():
        return custom
    return shutil.which("soffice") or shutil.which("libreoffice")


def _rar_supported() -> bool:
    try:
        import rarfile  # noqa: F401
    except ImportError:
        return False
    tool = (os.environ.get("UNRAR_TOOL") or "").strip() or shutil.which("unrar")
    return bool(tool)


def _py7zr_supported() -> bool:
    try:
        import py7zr  # noqa: F401

        return True
    except ImportError:
        return False


def preview_capabilities() -> dict:
    inline = [
        ".pdf",
        ".docx",
        ".xlsx",
        ".xls",
        ".pptx",
        ".txt",
        ".csv",
        ".json",
        ".md",
        ".markdown",
        ".mp3",
        ".wav",
        ".ogg",
        ".m4a",
        ".mp4",
        ".webm",
    ]
    inline.extend([".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"])
    listing = [".zip"]
    download_only = [".ppt", ".heic"]
    if _libreoffice_bin():
        inline.append(".doc")
    else:
        download_only.append(".doc")
    if _rar_supported():
        listing.append(".rar")
    else:
        download_only.append(".rar")
    if _py7zr_supported():
        listing.append(".7z")
    else:
        download_only.append(".7z")

    return {
        "version": 2,
        "inline": sorted(set(inline)),
        "listing_only": sorted(set(listing)),
        "download_only": sorted(set(download_only)),
        "pdf_visual_max_bytes": MAX_PDF_EMBED_BYTES,
        "media_max_bytes": MAX_MEDIA_PREVIEW_BYTES,
        "limits": {
            "text_chars": MAX_TEXT_CHARS,
            "pdf_pages": MAX_PDF_PAGES,
            "zip_entries": MAX_ZIP_ENTRIES,
            "csv_rows": MAX_CSV_ROWS,
        },
        "features": {
            "pdf_visual": True,
            "libreoffice_doc": bool(_libreoffice_bin()),
            "rar_listing": _rar_supported(),
            "seven_zip_listing": _py7zr_supported(),
            "download_range": True,
        },
    }


def build_preview(raw: bytes, name: str, mime: str = "") -> dict:
    if len(raw) > MAX_ZIP_UNCOMPRESSED * 4:
        raise HTTPException(413, "Файл слишком большой для предпросмотра")
    suffix = PurePath(name or "file").suffix.lower()
    if suffix in {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}:
        from PIL import Image, ImageOps

        try:
            with Image.open(BytesIO(raw)) as image:
                image = ImageOps.exif_transpose(image)
                image.thumbnail((2400, 2400))
                output = BytesIO()
                image.convert("RGBA").save(output, format="PNG")
                encoded = base64.b64encode(output.getvalue()).decode("ascii")
                return {"kind": "image", "url": f"data:image/png;base64,{encoded}"}
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise HTTPException(
                422, "Не удалось прочитать изображение. Скачайте оригинал."
            ) from exc
    if suffix == ".pdf":
        return _preview_pdf(raw, mime)
    if suffix == ".docx":
        return _preview_docx(raw)
    if suffix == ".xlsx":
        return _preview_xlsx(raw)
    if suffix == ".xls":
        return _preview_xls(raw)
    if suffix == ".pptx":
        return _preview_pptx(raw)
    if suffix == ".doc":
        return _preview_doc_binary(raw)
    if suffix in {".txt", ".md", ".markdown", ".json"}:
        return _preview_text(raw, suffix)
    if suffix == ".csv":
        return _preview_csv(raw)
    if suffix == ".zip":
        return _preview_zip_listing(raw)
    if suffix == ".rar":
        return _preview_rar_listing(raw)
    if suffix == ".7z":
        return _preview_7z_listing(raw)
    if suffix in {".mp3", ".wav", ".ogg", ".m4a", ".mp4", ".webm"}:
        return _preview_media_meta(raw, suffix, mime)
    raise PreviewUnsupported(f"Просмотр формата {suffix or 'без расширения'} недоступен. Скачайте оригинал.")


def _preview_pdf(raw: bytes, mime: str) -> dict:
    try:
        from pypdf import PdfReader

        reader = PdfReader(BytesIO(raw))
        if len(reader.pages) > MAX_PDF_PAGES:
            raise HTTPException(413, "PDF слишком большой для просмотра")
        chunks = [page.extract_text() or "" for page in reader.pages[:MAX_PDF_PAGES]]
        text = "\n".join(chunks)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "Не удалось извлечь текст PDF. Скачайте оригинал") from exc
    if not text.strip():
        text = "Текст в документе не найден. Используйте визуальный просмотр или скачайте оригинал."
    page_count = min(len(reader.pages), MAX_PDF_PAGES)
    return {
        "kind": "pdf",
        "text": text[:MAX_TEXT_CHARS],
        "mime": mime or "application/pdf",
        "page_count": page_count,
        "visual": len(raw) <= MAX_PDF_EMBED_BYTES,
        "visual_mime": "application/pdf",
    }


def _preview_docx(raw: bytes) -> dict:
    try:
        with ZipFile(BytesIO(raw)) as archive:
            _guard_zip_archive(archive)
            document = archive.read("word/document.xml")
    except BadZipFile as exc:
        raise HTTPException(422, "Повреждённый DOCX") from exc
    root = ElementTree.fromstring(document)
    namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraphs = [
        "".join(node.text or "" for node in paragraph.iter(namespace + "t"))
        for paragraph in root.iter(namespace + "p")
    ]
    text = "\n".join(p for p in paragraphs if p.strip())
    if not text.strip():
        text = "Текст не извлечён. Скачайте оригинал."
    return {"kind": "docx", "text": text[:MAX_TEXT_CHARS]}


def _preview_xlsx(raw: bytes) -> dict:
    html, sheet_name, sheet_count = xlsx_preview_html(raw)
    return {
        "kind": "xlsx",
        "html": html,
        "sheet_name": sheet_name,
        "sheet_count": sheet_count,
    }


def _preview_xls(raw: bytes) -> dict:
    try:
        import xlrd
    except ImportError as exc:
        raise PreviewUnsupported("Просмотр XLS недоступен на сервере") from exc
    try:
        book = xlrd.open_workbook(file_contents=raw)
    except Exception as exc:
        raise HTTPException(422, "Не удалось открыть XLS") from exc
    sheet = book.sheet_by_index(0)
    max_row = min(sheet.nrows, MAX_XLS_ROWS)
    max_col = min(sheet.ncols, MAX_XLS_COLS)
    html_rows = []
    for r in range(max_row):
        tag = "th" if r == 0 else "td"
        cells = []
        for c in range(max_col):
            cells.append(f"<{tag}>{escape(str(sheet.cell_value(r, c)))}</{tag}>")
        html_rows.append("<tr>" + "".join(cells) + "</tr>")
    table = (
        '<table class="manager-sheet-preview"><tbody>'
        + "".join(html_rows)
        + "</tbody></table>"
    )
    return {
        "kind": "xls",
        "html": table,
        "sheet_name": sheet.name,
        "sheet_count": book.nsheets,
        "truncated": sheet.nrows > max_row or sheet.ncols > max_col,
    }


def _preview_pptx(raw: bytes) -> dict:
    try:
        with ZipFile(BytesIO(raw)) as archive:
            _guard_zip_archive(archive)
            slide_names = sorted(
                n
                for n in archive.namelist()
                if n.startswith("ppt/slides/slide") and n.endswith(".xml")
            )[:MAX_PPTX_SLIDES]
            ns = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
            parts = []
            for index, slide in enumerate(slide_names, start=1):
                root = ElementTree.fromstring(archive.read(slide))
                lines = [t.text for t in root.iter(ns + "t") if t.text and t.text.strip()]
                body = "\n".join(lines) or "(пустой слайд)"
                parts.append(f"Слайд {index}\n{body}")
    except BadZipFile as exc:
        raise HTTPException(422, "Повреждённый PPTX") from exc
    text = ("\n\n---\n\n").join(parts) or "Текст на слайдах не найден."
    return {"kind": "pptx", "text": text[:MAX_TEXT_CHARS], "slide_count": len(slide_names)}


def _preview_doc_binary(raw: bytes) -> dict:
    office = _libreoffice_bin()
    if not office:
        raise PreviewUnsupported(
            "Просмотр DOC требует LibreOffice на сервере (LIBREOFFICE_BIN). Скачайте оригинал.",
        )
    with tempfile.TemporaryDirectory(prefix="mgr-doc-") as directory:
        src = Path(directory) / "preview.doc"
        src.write_bytes(raw)
        try:
            subprocess.run(
                [
                    office,
                    "--headless",
                    "--norestore",
                    "--convert-to",
                    "txt:Text",
                    "--outdir",
                    directory,
                    str(src),
                ],
                check=True,
                timeout=120,
                capture_output=True,
            )
        except subprocess.TimeoutExpired as exc:
            raise HTTPException(408, "Конвертация DOC заняла слишком много времени") from exc
        except subprocess.CalledProcessError as exc:
            raise HTTPException(422, "Не удалось конвертировать DOC") from exc
        out = Path(directory) / "preview.txt"
        if not out.is_file():
            raise HTTPException(422, "LibreOffice не создал текстовый файл")
        text = out.read_text(encoding="utf-8", errors="replace")
    if not text.strip():
        text = "Текст не извлечён. Скачайте оригинал."
    return {"kind": "doc", "text": text[:MAX_TEXT_CHARS]}


def _preview_text(raw: bytes, suffix: str) -> dict:
    text = raw.decode("utf-8", errors="replace")
    if suffix == ".json":
        try:
            parsed = json.loads(text)
            text = json.dumps(parsed, ensure_ascii=False, indent=2)
        except json.JSONDecodeError:
            pass
    truncated = len(text) > MAX_TEXT_CHARS
    return {
        "kind": "text",
        "text": text[:MAX_TEXT_CHARS],
        "truncated": truncated,
        "mime": "text/plain",
    }


def _preview_csv(raw: bytes) -> dict:
    text = raw.decode("utf-8", errors="replace")
    reader = csv.reader(StringIO(text))
    rows: list[list[str]] = []
    for row in reader:
        rows.append(row[:MAX_CSV_COLS])
        if len(rows) >= MAX_CSV_ROWS:
            break
    if not rows:
        return {"kind": "csv", "html": "<p>Пустой CSV</p>", "rows": 0}
    html_rows = []
    for r_index, row in enumerate(rows):
        tag = "th" if r_index == 0 else "td"
        html_rows.append(
            "<tr>"
            + "".join(f"<{tag}>{escape(cell)}</{tag}>" for cell in row)
            + "</tr>",
        )
    table = (
        '<table class="manager-sheet-preview"><tbody>'
        + "".join(html_rows)
        + "</tbody></table>"
    )
    truncated = len(text) > MAX_TEXT_CHARS or len(rows) >= MAX_CSV_ROWS
    return {"kind": "csv", "html": table, "rows": len(rows), "truncated": truncated}


def _archive_listing_payload(
    entries: list[dict],
    *,
    entry_count: int,
    truncated: bool,
    archive_kind: str,
) -> dict:
    return {
        "kind": archive_kind,
        "entries": entries,
        "entry_count": entry_count,
        "truncated": truncated,
        "note": "Содержимое не распаковывается. Скачайте архив для извлечения файлов.",
    }


def _preview_zip_listing(raw: bytes) -> dict:
    try:
        with ZipFile(BytesIO(raw)) as archive:
            _guard_zip_archive(archive)
            infos = [i for i in archive.infolist() if not i.is_dir()]
            truncated = len(infos) > MAX_ZIP_ENTRIES
            entries = []
            uncompressed = 0
            for info in infos[:MAX_ZIP_ENTRIES]:
                uncompressed += info.file_size
                if uncompressed > MAX_ZIP_UNCOMPRESSED:
                    truncated = True
                    break
                entries.append(
                    {
                        "name": info.filename.replace("\\", "/"),
                        "size": info.file_size,
                        "compressed": info.compress_size,
                    },
                )
    except BadZipFile as exc:
        raise HTTPException(422, "Архив повреждён или не поддерживается") from exc
    return _archive_listing_payload(entries, entry_count=len(infos), truncated=truncated, archive_kind="zip")


def _preview_rar_listing(raw: bytes) -> dict:
    if not _rar_supported():
        raise PreviewUnsupported("Просмотр RAR недоступен (нужен пакет rarfile и unrar)")
    import rarfile

    tool = (os.environ.get("UNRAR_TOOL") or "").strip() or shutil.which("unrar")
    if tool:
        rarfile.UNRAR_TOOL = tool
    try:
        with rarfile.RarFile(BytesIO(raw)) as archive:
            infos = [i for i in archive.infolist() if not i.is_dir()]
            truncated = len(infos) > MAX_ZIP_ENTRIES
            entries = []
            uncompressed = 0
            for info in infos[:MAX_ZIP_ENTRIES]:
                uncompressed += info.file_size
                if uncompressed > MAX_ZIP_UNCOMPRESSED:
                    truncated = True
                    break
                entries.append(
                    {
                        "name": info.filename.replace("\\", "/"),
                        "size": info.file_size,
                        "compressed": info.compress_size,
                    },
                )
    except rarfile.Error as exc:
        raise HTTPException(422, "RAR повреждён или не поддерживается") from exc
    return _archive_listing_payload(entries, entry_count=len(infos), truncated=truncated, archive_kind="rar")


def _preview_7z_listing(raw: bytes) -> dict:
    if not _py7zr_supported():
        raise PreviewUnsupported("Просмотр 7z недоступен (нужен пакет py7zr)")
    import py7zr

    try:
        with py7zr.SevenZipFile(BytesIO(raw), mode="r") as archive:
            infos = [i for i in archive.list() if not i.is_directory]
            truncated = len(infos) > MAX_ZIP_ENTRIES
            entries = []
            uncompressed = 0
            for info in infos[:MAX_ZIP_ENTRIES]:
                uncompressed += info.uncompressed
                if uncompressed > MAX_ZIP_UNCOMPRESSED:
                    truncated = True
                    break
                entries.append(
                    {
                        "name": info.filename.replace("\\", "/"),
                        "size": info.uncompressed,
                        "compressed": info.compressed,
                    },
                )
    except Exception as exc:
        raise HTTPException(422, "7z повреждён или не поддерживается") from exc
    return _archive_listing_payload(entries, entry_count=len(infos), truncated=truncated, archive_kind="7z")


def _preview_media_meta(raw: bytes, suffix: str, mime: str) -> dict:
    if len(raw) > MAX_MEDIA_PREVIEW_BYTES:
        raise HTTPException(413, "Медиафайл слишком большой для встроенного просмотра")
    mime_map = {
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".ogg": "audio/ogg",
        ".m4a": "audio/mp4",
        ".mp4": "video/mp4",
        ".webm": "video/webm",
    }
    return {
        "kind": "media",
        "media_type": "video" if suffix in {".mp4", ".webm"} else "audio",
        "mime": mime or mime_map.get(suffix, "application/octet-stream"),
        "size": len(raw),
    }


def _guard_zip_archive(archive: ZipFile) -> None:
    infos = archive.infolist()
    if len(infos) > MAX_ARCHIVE_FILES:
        raise HTTPException(413, "Документ слишком велик для просмотра")
    total = sum(entry.file_size for entry in infos)
    if total > MAX_ZIP_UNCOMPRESSED:
        raise HTTPException(413, "Документ слишком велик для просмотра")
    for entry in infos:
        name = entry.filename.replace("\\", "/")
        if name.startswith("/") or ".." in name.split("/"):
            raise HTTPException(422, "Недопустимые имена в архиве")
