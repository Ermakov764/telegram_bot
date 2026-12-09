from __future__ import annotations

from app.processors import archive as archive_proc
from app.processors import epub as epub_proc
from app.processors import image as image_proc
from app.processors import media as media_proc
from app.processors import office as office_proc
from app.processors import pdf as pdf_proc
from app.processors import spreadsheet as sheet_proc
from app.processors import text as text_proc
from app.processors.types import PROCESSOR_VERSION, ProcessorResult


def preview_kind_for_mime(mime: str, name: str) -> str:
    lower = name.lower()
    if mime == "application/pdf" or lower.endswith(".pdf"):
        return "pdf"
    if mime.startswith("image/"):
        return "image"
    if "spreadsheet" in mime or lower.endswith((".xlsx", ".xls", ".ods", ".csv", ".tsv")):
        return "spreadsheet"
    if lower.endswith((".zip", ".tar", ".rar", ".7z")) or mime in {"application/zip", "application/x-7z-compressed"}:
        return "archive"
    if mime.startswith("text/") or lower.endswith((".txt", ".md", ".json", ".xml", ".py", ".js", ".sql", ".cpp", ".java")):
        return "text"
    if lower.endswith((".doc", ".docx", ".odt", ".rtf", ".ppt", ".pptx", ".odp")):
        return "office"
    if lower.endswith((".mp4", ".webm", ".mov", ".mp3", ".wav", ".ogg", ".m4a")) or mime.startswith(("video/", "audio/")):
        return "media"
    if lower.endswith((".epub", ".fb2")):
        return "epub"
    return "binary"


def process_preview(kind: str, raw: bytes, name: str, mime: str) -> ProcessorResult:
    if kind == "pdf":
        return pdf_proc.process(raw, name)
    if kind == "spreadsheet":
        return sheet_proc.process(raw, name, mime)
    if kind == "image":
        return image_proc.process(raw, name)
    if kind == "archive":
        return archive_proc.process(raw, name)
    if kind == "text":
        return text_proc.process(raw, name)
    if kind == "office":
        return office_proc.process(raw, name)
    if kind == "media":
        return media_proc.process(raw, name)
    if kind == "epub":
        return epub_proc.process(raw, name)
    return ProcessorResult("binary", {"unsupported": True}, [])