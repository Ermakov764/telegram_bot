from __future__ import annotations

import fitz

from app.processors.types import PROCESSOR_VERSION, ProcessorResult


MAX_THUMB_PAGES = 12
MAX_TEXT_PAGES = 40


def process(raw: bytes, name: str) -> ProcessorResult:
    doc = fitz.open(stream=raw, filetype="pdf")
    page_count = doc.page_count
    text_parts = []
    for index in range(min(page_count, MAX_TEXT_PAGES)):
        text_parts.append(doc.load_page(index).get_text("text")[:8000])
    text = "\n".join(text_parts)[:50000]
    metadata = {
        "page_count": page_count,
        "processor_version": PROCESSOR_VERSION,
        "large_pdf": page_count > 100,
    }
    artifacts = []
    if text:
        artifacts.append(("text_extract", text.encode("utf-8"), "text/plain; charset=utf-8"))
    for index in range(min(page_count, MAX_THUMB_PAGES)):
        pix = doc.load_page(index).get_pixmap(matrix=fitz.Matrix(0.65, 0.65), alpha=False)
        artifacts.append((f"page_{index + 1}_thumb", pix.tobytes("png"), "image/png"))
    return ProcessorResult("pdf", metadata, artifacts)