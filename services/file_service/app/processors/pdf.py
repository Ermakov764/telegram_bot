from __future__ import annotations

import fitz

from app.processors.types import PROCESSOR_VERSION, ProcessorResult


def process(raw: bytes, name: str) -> ProcessorResult:
    doc = fitz.open(stream=raw, filetype="pdf")
    pages = min(doc.page_count, 500)
    text_parts = []
    for index in range(min(pages, 20)):
        text_parts.append(doc.load_page(index).get_text("text")[:8000])
    text = "\n".join(text_parts)[:50000]
    metadata = {"page_count": doc.page_count, "processor_version": PROCESSOR_VERSION}
    artifacts = []
    if text:
        artifacts.append(("text_extract", text.encode("utf-8"), "text/plain; charset=utf-8"))
    return ProcessorResult("pdf", metadata, artifacts)