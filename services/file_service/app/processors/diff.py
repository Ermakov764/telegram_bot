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


def process_spreadsheet(meta_a: dict, meta_b: dict) -> ProcessorResult:
    """Cell-level diff for spreadsheet metadata (UFS-18)."""
    sheets_a = meta_a.get("sheets") or []
    sheets_b = meta_b.get("sheets") or []
    changes: list[dict] = []
    for idx in range(max(len(sheets_a), len(sheets_b))):
        sa = sheets_a[idx] if idx < len(sheets_a) else {}
        sb = sheets_b[idx] if idx < len(sheets_b) else {}
        name = sb.get("name") or sa.get("name") or f"Sheet{idx + 1}"
        ra = sa.get("rows") or []
        rb = sb.get("rows") or []
        max_r = max(len(ra), len(rb))
        max_c = 0
        for r in ra + rb:
            max_c = max(max_c, len(r))
        for r in range(max_r):
            row_a = ra[r] if r < len(ra) else []
            row_b = rb[r] if r < len(rb) else []
            for c in range(max(max_c, len(row_a), len(row_b))):
                va = row_a[c] if c < len(row_a) else ""
                vb = row_b[c] if c < len(row_b) else ""
                if str(va) != str(vb):
                    changes.append({"sheet": name, "row": r, "col": c, "from": va, "to": vb})
                    if len(changes) >= 2000:
                        break
            if len(changes) >= 2000:
                break
        if len(changes) >= 2000:
            break
    meta = {
        "kind": "spreadsheet",
        "processor_version": PROCESSOR_VERSION,
        "cell_changes": changes,
        "truncated": len(changes) >= 2000,
        "summary": f"{len(changes)} ячеек изменено",
    }
    return ProcessorResult("diff", meta, [])


def process_bytes(raw_a: bytes, raw_b: bytes) -> ProcessorResult:
    return process_text(
        raw_a.decode("utf-8", errors="replace"),
        raw_b.decode("utf-8", errors="replace"),
    )


def process_with_kind(
    *,
    kind: str,
    raw_a: bytes,
    raw_b: bytes,
    meta_a: dict | None = None,
    meta_b: dict | None = None,
) -> ProcessorResult:
    if kind == "spreadsheet" and meta_a is not None and meta_b is not None:
        return process_spreadsheet(meta_a, meta_b)
    if kind == "spreadsheet":
        try:
            from app.processors.spreadsheet import process as sheet_process

            ma = sheet_process(raw_a, "a.ods", "application/vnd.oasis.opendocument.spreadsheet").metadata
            mb = sheet_process(raw_b, "b.ods", "application/vnd.oasis.opendocument.spreadsheet").metadata
            return process_spreadsheet(ma, mb)
        except Exception:
            pass
    return process_bytes(raw_a, raw_b)