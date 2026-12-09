from __future__ import annotations

import re
import zipfile
from io import BytesIO

from app.processors.types import PROCESSOR_VERSION, ProcessorResult


def process(raw: bytes, name: str) -> ProcessorResult:
    if not raw.startswith(b"PK"):
        return ProcessorResult("epub", {"status": "unsupported"}, [])
    chapters: list[dict] = []
    try:
        with zipfile.ZipFile(BytesIO(raw)) as zf:
            for info in zf.infolist()[:200]:
                if not info.filename.lower().endswith((".xhtml", ".html", ".htm")):
                    continue
                text = zf.read(info).decode("utf-8", errors="replace")
                plain = re.sub(r"<[^>]+>", " ", text)
                chapters.append({"id": info.filename, "title": info.filename, "text": plain[:8000]})
    except zipfile.BadZipFile:
        return ProcessorResult("epub", {"status": "corrupt"}, [])
    return ProcessorResult(
        "epub",
        {"status": "ready", "processor_version": PROCESSOR_VERSION, "chapters": chapters[:50]},
        [],
    )