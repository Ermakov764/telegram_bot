from __future__ import annotations

import csv
import io

from openpyxl import load_workbook

from app.processors.types import PROCESSOR_VERSION, ProcessorResult

MAX_SHEETS = 20
MAX_ROWS = 1000
MAX_COLS = 50


def _rows_from_xls(raw: bytes) -> list[dict]:
    import xlrd

    book = xlrd.open_workbook(file_contents=raw)
    sheets = []
    for idx, sheet in enumerate(book.sheets()[:MAX_SHEETS]):
        rows = []
        for r in range(min(sheet.nrows, MAX_ROWS)):
            row = []
            for c in range(min(sheet.ncols, MAX_COLS)):
                row.append(str(sheet.cell_value(r, c))[:200])
            rows.append(row)
        sheets.append({"name": sheet.name or f"Sheet{idx + 1}", "rows": rows})
    return sheets


def _rows_from_ods(raw: bytes) -> list[dict]:
    from odf import table, teletype
    from odf.opendocument import load

    doc = load(io.BytesIO(raw))
    sheets = []
    for idx, sheet_el in enumerate(doc.spreadsheet.getElementsByType(table.Table)[:MAX_SHEETS]):
        rows = []
        for row_el in sheet_el.getElementsByType(table.TableRow):
            if len(rows) >= MAX_ROWS:
                break
            row = []
            for cell in row_el.getElementsByType(table.TableCell):
                if len(row) >= MAX_COLS:
                    break
                repeats = int(cell.getAttribute("numbercolumnsrepeated") or 1)
                value = teletype.extractText(cell).strip()[:200]
                for _ in range(min(repeats, MAX_COLS - len(row))):
                    row.append(value)
            rows.append(row)
        name = sheet_el.getAttribute("name") or f"Sheet{idx + 1}"
        sheets.append({"name": name, "rows": rows})
    return sheets


def process(raw: bytes, name: str, mime: str) -> ProcessorResult:
    lower = name.lower()
    if lower.endswith(".ods"):
        return ProcessorResult(
            "spreadsheet",
            {"sheets": _rows_from_ods(raw), "processor_version": PROCESSOR_VERSION},
            [],
        )
    if lower.endswith(".xls") and not lower.endswith(".xlsx"):
        return ProcessorResult(
            "spreadsheet",
            {"sheets": _rows_from_xls(raw), "processor_version": PROCESSOR_VERSION},
            [],
        )
    if lower.endswith(".csv") or lower.endswith(".tsv"):
        delimiter = "\t" if lower.endswith(".tsv") else ","
        rows = []
        for row in csv.reader(io.StringIO(raw.decode("utf-8", errors="replace")), delimiter=delimiter):
            rows.append(row[:MAX_COLS])
            if len(rows) >= MAX_ROWS:
                break
        return ProcessorResult("spreadsheet", {"sheets": [{"name": "Sheet1", "rows": rows}], "processor_version": PROCESSOR_VERSION}, [])
    wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    sheets = []
    for ws in wb.worksheets[:MAX_SHEETS]:
        rows = []
        for r_index, row in enumerate(ws.iter_rows(min_row=1, max_row=MAX_ROWS, max_col=MAX_COLS, values_only=True)):
            if r_index >= MAX_ROWS:
                break
            rows.append([("" if cell is None else str(cell))[:200] for cell in row])
        sheets.append({"name": ws.title, "rows": rows})
    return ProcessorResult("spreadsheet", {"sheets": sheets, "processor_version": PROCESSOR_VERSION}, [])