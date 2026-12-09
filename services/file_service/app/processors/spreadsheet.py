from __future__ import annotations

import csv
import io

from openpyxl import load_workbook

from app.processors.types import PROCESSOR_VERSION, ProcessorResult


def process(raw: bytes, name: str, mime: str) -> ProcessorResult:
    lower = name.lower()
    if lower.endswith(".csv") or lower.endswith(".tsv"):
        delimiter = "\t" if lower.endswith(".tsv") else ","
        rows = []
        for row in csv.reader(io.StringIO(raw.decode("utf-8", errors="replace")), delimiter=delimiter):
            rows.append(row[:30])
            if len(rows) >= 100:
                break
        return ProcessorResult("spreadsheet", {"sheets": [{"name": "Sheet1", "rows": rows}], "processor_version": PROCESSOR_VERSION}, [])
    wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    sheets = []
    for ws in wb.worksheets[:10]:
        rows = []
        for r_index, row in enumerate(ws.iter_rows(min_row=1, max_row=100, max_col=30, values_only=True)):
            if r_index >= 100:
                break
            rows.append([("" if cell is None else str(cell))[:200] for cell in row])
        sheets.append({"name": ws.title, "rows": rows})
    return ProcessorResult("spreadsheet", {"sheets": sheets, "processor_version": PROCESSOR_VERSION}, [])