#!/usr/bin/env python3
"""Unit checks for UFS processors (no Docker required)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FS = ROOT / "services" / "file_service"
sys.path.insert(0, str(FS))

from app.processors.diff import process_text  # noqa: E402
from app.processors.text import process as text_process  # noqa: E402


def test_diff():
    result = process_text("line1\nline2", "line1\nline3")
    assert result.metadata.get("hunks")


def test_text():
    result = text_process(b"hello", "t.txt")
    assert result.metadata.get("preview") == "hello"


def test_spreadsheet_diff():
    from app.processors.diff import process_spreadsheet

    meta_a = {"sheets": [{"name": "S1", "rows": [["a", "1"]]}]}
    meta_b = {"sheets": [{"name": "S1", "rows": [["a", "2"]]}]}
    result = process_spreadsheet(meta_a, meta_b)
    assert result.metadata.get("cell_changes")


def test_csv_optional():
    try:
        from app.processors.spreadsheet import process as sheet_process
    except ImportError:
        return
    raw = b"a,b\n1,2\n"
    result = sheet_process(raw, "t.csv", "text/csv")
    assert result.metadata["sheets"][0]["rows"][0] == ["a", "b"]


def main():
    test_diff()
    test_text()
    test_spreadsheet_diff()
    test_csv_optional()
    print("OK ufs unit")


if __name__ == "__main__":
    main()