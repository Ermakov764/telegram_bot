from __future__ import annotations

from html import escape
from io import BytesIO

from openpyxl import load_workbook
from openpyxl.styles.colors import COLOR_INDEX
from openpyxl.utils import get_column_letter

MAX_PREVIEW_ROWS = 200
MAX_PREVIEW_COLS = 40

_OFFICE_THEME = [
    "#000000",
    "#FFFFFF",
    "#1F497D",
    "#EEECE1",
    "#4F81BD",
    "#C0504D",
    "#9BBB59",
    "#8064A2",
    "#4BACC6",
    "#F79646",
]


def _rgb_string_to_css(rgb: str | None) -> str | None:
    if not rgb:
        return None
    s = str(rgb).replace("#", "").upper()
    if len(s) == 8:
        s = s[2:]
    if len(s) == 6:
        return f"#{s}"
    return None


def _openpyxl_color_to_css(color) -> str | None:  # noqa: ANN001
    if color is None:
        return None
    rgb = getattr(color, "rgb", None)
    if rgb:
        css = _rgb_string_to_css(rgb)
        if css:
            return css
    idx = getattr(color, "index", None)
    if idx is not None and 0 <= idx < len(COLOR_INDEX):
        raw = COLOR_INDEX[idx]
        return _rgb_string_to_css(raw)
    theme = getattr(color, "theme", None)
    if theme is not None:
        if 0 <= theme < len(_OFFICE_THEME):
            return _OFFICE_THEME[theme]
    return None


def _cell_display(cell) -> str:
    if cell.value is None:
        return ""
    return str(cell.value)


def _cell_style_dict(cell) -> dict[str, str]:
    out: dict[str, str] = {}
    font = cell.font
    if font:
        if font.bold:
            out["font-weight"] = "700"
        if font.italic:
            out["font-style"] = "italic"
        if font.underline and font.underline != "none":
            out["text-decoration"] = "underline"
        if font.size:
            out["font-size"] = f"{int(font.size)}pt"
        col = _openpyxl_color_to_css(font.color)
        if col and col.upper() not in ("#FFFFFF",):
            out["color"] = col
    fill = cell.fill
    if fill and fill.fill_type == "solid":
        bg = _openpyxl_color_to_css(fill.fgColor)
        if bg and bg.upper() not in ("#FFFFFF", "#FFFFFFFF"):
            out["background-color"] = bg
    align = cell.alignment
    if align and align.horizontal:
        out["text-align"] = align.horizontal
    return out


def _style_attr(styles: dict[str, str]) -> str:
    if not styles:
        return ""
    inner = ";".join(f"{k}:{v}" for k, v in styles.items())
    return f' style="{escape(inner, quote=True)}"'


def xlsx_preview_html(data: bytes) -> tuple[str, str, int]:
    """Return (html_table_fragment, active_sheet_name, sheet_count)."""
    wb = load_workbook(BytesIO(data), data_only=True)
    sheet_count = len(wb.sheetnames)
    ws = wb.active
    if ws is None:
        raise ValueError("no sheets")

    min_row = ws.min_row or 1
    min_col = ws.min_column or 1
    max_row = min(ws.max_row or 1, min_row + MAX_PREVIEW_ROWS - 1)
    max_col = min(ws.max_column or 1, min_col + MAX_PREVIEW_COLS - 1)

    parts: list[str] = [
        '<table class="file-lightbox__sheet file-lightbox__sheet--excel">',
        "<thead><tr>",
        '<th class="file-lightbox__sheet-corner"></th>',
    ]
    for c in range(min_col, max_col + 1):
        parts.append(
            f'<th class="file-lightbox__sheet-col-h">{escape(get_column_letter(c))}</th>'
        )
    parts.append("</tr></thead><tbody>")

    for r in range(min_row, max_row + 1):
        parts.append("<tr>")
        parts.append(f'<th class="file-lightbox__sheet-row-h">{r}</th>')
        for c in range(min_col, max_col + 1):
            cell = ws.cell(row=r, column=c)
            parts.append(
                f"<td{_style_attr(_cell_style_dict(cell))}>{escape(_cell_display(cell))}</td>"
            )
        parts.append("</tr>")
    parts.append("</tbody></table>")
    return "".join(parts), ws.title, sheet_count