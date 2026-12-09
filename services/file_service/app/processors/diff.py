from __future__ import annotations

import difflib

from app.processors.types import PROCESSOR_VERSION, ProcessorResult


def process_text(a: str, b: str) -> ProcessorResult:
    lines_a = a.splitlines()
    lines_b = b.splitlines()
    diff = list(difflib.unified_diff(lines_a, lines_b, lineterm=""))
    meta = {
        "kind": "text",
        "processor_version": PROCESSOR_VERSION,
        "hunks": diff[:500],
        "lines_added": max(0, len(lines_b) - len(lines_a)),
        "lines_removed": max(0, len(lines_a) - len(lines_b)),
    }
    return ProcessorResult("diff", meta, [])


def process_bytes(raw_a: bytes, raw_b: bytes) -> ProcessorResult:
    return process_text(
        raw_a.decode("utf-8", errors="replace"),
        raw_b.decode("utf-8", errors="replace"),
    )