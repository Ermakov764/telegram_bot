from __future__ import annotations

from app.processors.types import PROCESSOR_VERSION, ProcessorResult


def process(raw: bytes, name: str) -> ProcessorResult:
    text = raw.decode("utf-8", errors="replace")[:200_000]
    lines = text.splitlines()
    return ProcessorResult(
        "text",
        {"line_count": len(lines), "processor_version": PROCESSOR_VERSION, "preview": text[:16000]},
        [("text_extract", text[:200_000].encode("utf-8"), "text/plain; charset=utf-8")],
    )